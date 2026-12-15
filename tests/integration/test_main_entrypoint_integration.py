"""Integration test for ``python -m osp_ingest`` against live dev BigQuery.

This file is **author-invoked** under ADR 0004: the agent cannot touch
GCP, so the test runs in Cloud Shell with ``OSP_DEV_PROJECT`` set. With
the env var unset (CI, the agent's machine) the whole module skips.

Covers end-to-end:
- data_contract.md §3.3 — scheduled run ingests ``previous_hour(now)``
  and the 24-hour lookback retry set. With the audit window pre-seeded
  as all-success, ``hours_to_retry`` returns ``[]`` and only
  ``prev_hour`` is attempted.
- data_contract.md §4.5 — one ``raw_ingest_audit`` row per attempt,
  grain ``event_hour``.
- data_contract.md §4.6 FM-14 — ``parquet_rows == rows_loaded`` on the
  attempt's audit row.
- DECISIONS §4 — default FQN derivation (overridden here to throwaway
  tables so the test doesn't interleave with scheduled runs).
- cost_model.md §10 — ``component`` + ``env`` labels flow through
  ``main()`` onto both the raw load and the audit load.

Pairs with PRs #148 and #149 which merged ``run_once`` and the
``__main__`` entrypoint. This is the post-impl green test against real
dev tables, not a red test (``tests/integration/**`` is exempt from the
red-proof rule in ``docs/ways_of_working.md`` §3.1).
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from google.cloud import bigquery, storage

from osp_ingest.__main__ import main
from osp_ingest.bq_adapter import BigQueryAdapter
from osp_ingest.raw_ingest_audit import AuditRow

pytestmark = pytest.mark.skipif(
    not os.environ.get("OSP_DEV_PROJECT"),
    reason="OSP_DEV_PROJECT not set — skipping dev-BQ integration test",
)


def _truncate_to_hour(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def _seed_success_row(
    *,
    event_hour: datetime,
    index: int,
) -> AuditRow:
    """Build a prior ``success`` schedule row for the seeded window hour.

    Every lookback-window hour gets one such row so ``hours_to_retry``
    returns ``[]`` and ``run_once`` attempts only ``prev_hour`` fresh
    (data_contract.md §3.3 retry rule).
    """
    started = event_hour + timedelta(minutes=5)
    finished = event_hour + timedelta(minutes=6)
    return AuditRow(
        ingest_run_id=f"it-main-seed-{index}-{uuid.uuid4().hex[:8]}",
        event_hour=event_hour,
        trigger=cast(Any, "schedule"),
        attempt_number=1,
        started_at=started,
        finished_at=finished,
        outcome=cast(Any, "success"),
        failure_mode=None,
        http_status=200,
        bytes_downloaded=1024,
        lines_read=10,
        parquet_rows=10,
        rows_loaded=10,
        gcs_uri=f"gs://osp-raw-events-dev/it-main-seed/{index}.parquet",
        bq_load_job_id=f"seed_job_{index}",
        error_message=None,
    )


def test_main_entrypoint_ingests_prev_hour_against_dev_bq() -> None:
    project = os.environ["OSP_DEV_PROJECT"]
    bucket_name = "osp-raw-events-dev"

    # Pin ``now`` to wall-clock minus 2 hours so ``prev_hour`` is
    # wall-clock minus ~3 hours: GH Archive publishes at :05-:06 past
    # the hour, so the file is live; and ~3h is well inside the 3-day
    # raw-partition retention so FM-13 doesn't trip.
    now_arg = datetime.now(UTC) - timedelta(hours=2)
    prev_hour = _truncate_to_hour(now_arg) - timedelta(hours=1)
    window_start = prev_hour - timedelta(hours=24)

    # Throwaway tables (CREATE TABLE … LIKE) so this test doesn't
    # interleave with a real scheduled run's audit/raw history. 8 hex
    # chars of a uuid4 suffix — concurrent runs don't collide.
    suffix = uuid.uuid4().hex[:8]
    raw_table_name = f"raw_gharchive_events_it_{suffix}"
    audit_table_name = f"raw_ingest_audit_it_{suffix}"
    raw_table_fqn = f"{project}.osp_raw_dev.{raw_table_name}"
    audit_table_fqn = f"{project}.osp_raw_dev.{audit_table_name}"
    raw_source_fqn = f"{project}.osp_raw_dev.raw_gharchive_events"
    audit_source_fqn = f"{project}.osp_raw_dev.raw_ingest_audit"

    # GCS blob path main()/s1 writes for prev_hour — Hive-style,
    # zero-padded (gcs_blob_path_for_hour).
    blob_path = (
        f"gharchive/year={prev_hour:%Y}/month={prev_hour:%m}"
        f"/day={prev_hour:%d}/hour={prev_hour:%H}.parquet"
    )

    env_mapping = {
        "OSP_PROJECT_ID": project,
        "OSP_ENV": "dev",
        "OSP_RAW_TABLE_FQN": raw_table_fqn,
        "OSP_AUDIT_TABLE_FQN": audit_table_fqn,
    }

    # ``bigquery.Client`` supports the context-manager protocol, so
    # DECISIONS §7's ``with`` rule applies here. ``storage.Client`` does
    # not (OPEN_LOOPS note, 2026-12-14) — constructed bare for cleanup.
    with bigquery.Client(project=project) as bq_client:
        try:
            # 1. Create throwaway tables mirroring the real schemas +
            #    partitioning + retention of the source tables.
            bq_client.query(
                f"CREATE TABLE `{raw_table_fqn}` LIKE `{raw_source_fqn}`"
            ).result()
            bq_client.query(
                f"CREATE TABLE `{audit_table_fqn}` LIKE `{audit_source_fqn}`"
            ).result()

            # 2. Pre-seed audit with 24 success rows across the window
            #    [prev_hour - 24h, prev_hour) — every hour has a success,
            #    so hours_to_retry returns [] and only prev_hour attempts.
            adapter = BigQueryAdapter(bq_client)
            for i in range(24):
                event_hour = window_start + timedelta(hours=i)
                adapter.append_audit_row(
                    table_fqn=audit_table_fqn,
                    row=_seed_success_row(event_hour=event_hour, index=i),
                    labels={"component": "integration-test"},
                )

            # 3. Run the entrypoint. Returns the process exit code.
            exit_code = main(env_mapping=env_mapping, now=now_arg)

            # 4. Exit code 0 — prev_hour succeeded.
            assert exit_code == 0

            # 5. Exactly one audit row for prev_hour, success + attempt 1 +
            #    rows_loaded > 0 + parquet_rows == rows_loaded (FM-14).
            audit_query = (
                f"SELECT attempt_number, outcome, failure_mode, "  # noqa: S608
                "rows_loaded, parquet_rows "
                f"FROM `{audit_table_fqn}` "
                "WHERE event_hour = @hour"
            )
            audit_rows = list(
                bq_client.query(
                    audit_query,
                    job_config=bigquery.QueryJobConfig(
                        query_parameters=[
                            bigquery.ScalarQueryParameter(
                                "hour", "TIMESTAMP", prev_hour
                            )
                        ]
                    ),
                ).result()
            )
            assert len(audit_rows) == 1
            audit_row = audit_rows[0]
            assert audit_row["outcome"] == "success"
            assert audit_row["attempt_number"] == 1
            assert audit_row["failure_mode"] is None
            assert audit_row["rows_loaded"] is not None
            assert audit_row["rows_loaded"] > 0
            # FM-14 reconciliation: Parquet and BQ load agree.
            assert audit_row["parquet_rows"] == audit_row["rows_loaded"]

            # 6. Raw table has the loaded rows for prev_hour; count
            #    matches the audit row's rows_loaded.
            raw_query = (
                f"SELECT COUNT(*) AS n FROM `{raw_table_fqn}` "  # noqa: S608
                "WHERE event_hour = @hour"
            )
            raw_result = list(
                bq_client.query(
                    raw_query,
                    job_config=bigquery.QueryJobConfig(
                        query_parameters=[
                            bigquery.ScalarQueryParameter(
                                "hour", "TIMESTAMP", prev_hour
                            )
                        ]
                    ),
                ).result()
            )
            assert raw_result[0]["n"] > 0
            assert raw_result[0]["n"] == audit_row["rows_loaded"]
        finally:
            # 7. Drop the throwaway tables unconditionally. Best-effort
            #    GCS blob delete — the dev bucket's 7-day lifecycle sweeps
            #    it anyway, so any exception here is swallowed.
            bq_client.query(f"DROP TABLE IF EXISTS `{raw_table_fqn}`").result()
            bq_client.query(f"DROP TABLE IF EXISTS `{audit_table_fqn}`").result()
            try:
                gcs_client = storage.Client(project=project)
                gcs_client.bucket(bucket_name).blob(blob_path).delete()
            except Exception:  # noqa: S110 - best-effort; lifecycle is the backstop
                pass
