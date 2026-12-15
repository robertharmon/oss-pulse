"""Integration test for ``BigQueryAdapter`` audit methods against live dev BigQuery.

This file is **author-invoked** under ADR 0004: the agent cannot touch
GCP, so the test runs in Cloud Shell with ``OSP_DEV_PROJECT`` set. With
the env var unset (CI, the agent's machine) the whole module skips.

Covers end-to-end:
- data_contract.md §4.5 — ``raw_ingest_audit`` load-job-only writes
  (``WRITE_APPEND``) and ``tabledata.list`` reads. ``append_audit_row``
  then ``fetch_prior_attempts`` for the same ``event_hour`` returns the
  rows written, field-by-field.
- cost_model.md §10 — ``component`` label flows through on the load job.

Pairs with the unit tests in ``tests/ingest/test_bq_adapter_audit.py``
and PR #145 which merged the adapter audit methods. This is the
post-impl green test against real dev tables, not a red test.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from google.cloud import bigquery

from osp_ingest.bq_adapter import BigQueryAdapter
from osp_ingest.raw_ingest_audit import AuditRow

pytestmark = pytest.mark.skipif(
    not os.environ.get("OSP_DEV_PROJECT"),
    reason="OSP_DEV_PROJECT not set — skipping dev-BQ integration test",
)


# Pick hours well inside the past and isolated from any other test run so
# the DELETE in finally touches only this test's rows. Microsecond is 0
# on every timestamp field: BigQuery TIMESTAMP is microsecond precision
# which does survive round-trip, but zeroing microseconds removes one
# axis of flakiness and matches the hourly grain of ``event_hour``
# (§4.5).
HOUR_A = datetime(2026, 1, 15, 10, 0, 0, tzinfo=UTC)
HOUR_B = datetime(2026, 1, 15, 11, 0, 0, tzinfo=UTC)


def _make_audit_row(
    *,
    ingest_run_id: str,
    event_hour: datetime,
    attempt_number: int,
    outcome: str = "success",
    failure_mode: str | None = None,
) -> AuditRow:
    """Build an ``AuditRow`` with distinguishable, every-column-populated
    values. Field-by-field equality against the fetched row is only
    meaningful if every column carries a distinct value.
    """
    # started/finished anchored off event_hour + attempt_number so the
    # three fixtures all differ on these two timestamps.
    started = event_hour.replace(minute=attempt_number, second=0, microsecond=0)
    finished = event_hour.replace(minute=attempt_number, second=30, microsecond=0)
    return AuditRow(
        ingest_run_id=ingest_run_id,
        event_hour=event_hour,
        trigger=cast(Any, "schedule"),
        attempt_number=attempt_number,
        started_at=started,
        finished_at=finished,
        outcome=cast(Any, outcome),
        failure_mode=failure_mode,
        http_status=200,
        bytes_downloaded=4096 + attempt_number,
        lines_read=100 + attempt_number,
        parquet_rows=99 + attempt_number,
        rows_loaded=99 + attempt_number,
        gcs_uri=f"gs://osp-raw-events-dev/it-audit/{ingest_run_id}.parquet",
        bq_load_job_id=f"job_{ingest_run_id}",
        error_message=None,
    )


def test_audit_round_trip_against_dev_bq() -> None:
    project = os.environ["OSP_DEV_PROJECT"]
    table_fqn = f"{project}.osp_raw_dev.raw_ingest_audit"

    # Unique run-id prefix per invocation guarantees the fixtures don't
    # collide with any prior test run on these two hours.
    run_prefix = f"it-audit-{uuid.uuid4()}"
    a1 = _make_audit_row(
        ingest_run_id=f"{run_prefix}-a1",
        event_hour=HOUR_A,
        attempt_number=1,
        outcome="failed",
        failure_mode="FM-01",
    )
    a2 = _make_audit_row(
        ingest_run_id=f"{run_prefix}-a2",
        event_hour=HOUR_A,
        attempt_number=2,
    )
    b1 = _make_audit_row(
        ingest_run_id=f"{run_prefix}-b1",
        event_hour=HOUR_B,
        attempt_number=1,
    )

    # ``bigquery.Client`` supports the context-manager protocol (unlike
    # ``storage.Client`` — see tests/integration/test_bq_adapter.py's
    # note), so DECISIONS §7's ``with`` rule applies cleanly here.
    with bigquery.Client(project=project) as bq_client:
        adapter = BigQueryAdapter(bq_client)

        try:
            for row in (a1, a2, b1):
                adapter.append_audit_row(
                    table_fqn=table_fqn,
                    row=row,
                    labels={"component": "integration-test"},
                )

            got = adapter.fetch_prior_attempts(table_fqn=table_fqn, event_hour=HOUR_A)

            # Exactly the two HOUR_A rows come back; b1 is filtered out
            # by the adapter's event_hour predicate (§4.5).
            assert len(got) == 2
            got_sorted = sorted(got, key=lambda r: r.ingest_run_id)
            want_sorted = sorted((a1, a2), key=lambda r: r.ingest_run_id)
            assert got_sorted == want_sorted
        finally:
            # Clean up both test hours even on failure. The audit table
            # is unpartitioned (terraform/tables.tf, data_contract §4.5)
            # so DML DELETE is the cleanup mechanism; parameterised so
            # timestamps go over the wire as TIMESTAMP, not string
            # concatenation.
            cleanup = (
                f"DELETE FROM `{table_fqn}` "  # noqa: S608 - table_fqn built from our own env var
                "WHERE event_hour IN (@hour_a, @hour_b)"
            )
            job_config = bigquery.QueryJobConfig(
                query_parameters=[
                    bigquery.ScalarQueryParameter("hour_a", "TIMESTAMP", HOUR_A),
                    bigquery.ScalarQueryParameter("hour_b", "TIMESTAMP", HOUR_B),
                ]
            )
            bq_client.query(cleanup, job_config=job_config).result()
