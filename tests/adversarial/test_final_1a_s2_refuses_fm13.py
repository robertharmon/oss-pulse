"""Final round attempt 1a — FM-13 at the s1 ↔ s2 handoff.

Target: FM-13 (data_contract.md §4.6). An ``IngestResult`` with
``expected_hour`` 4 days in the past (older than raw's 3-day partition
expiration) must make s2's pre-flight refuse the load. Expected:

- ``bq_client.load_parquet_from_gcs`` is never called (the fake's call
  counter stays at 0).
- The assembled audit row has ``outcome='failed'``, ``failure_mode='FM-13'``,
  ``rows_loaded is None`` and ``bq_load_job_id is None`` — per §4.6, no
  load attempted means no load metadata.

Realistic input: an operator kicks off a backfill for an old hour by
hand and accidentally points it at the partition-expiring raw table
instead of the backfill twin. The pre-flight has to catch it before the
load job issues a WRITE_TRUNCATE on a partition BigQuery would immediately
drop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from osp_ingest.chain import assemble_audit_row
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import IngestResult
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import (
    LoadJobOutcome,
    load_hour,
)

_THREE_DAYS_MS = 3 * 24 * 60 * 60 * 1000
_RAW_TABLE = "proj.osp_raw_dev.raw_gharchive_events"
_GCS_URI = "gs://osp-raw-events-dev/2026/12/03/10.parquet"


@dataclass
class _FakeBQ:
    expiration_ms_return: int | None = _THREE_DAYS_MS
    load_return: LoadJobOutcome = field(
        default_factory=lambda: LoadJobOutcome(
            bq_load_job_id="job_x", rows_loaded=12_345
        )
    )
    load_calls: list[dict[str, Any]] = field(default_factory=list)

    def get_partition_expiration_ms(self, table_fqn: str) -> int | None:
        return self.expiration_ms_return

    def load_parquet_from_gcs(self, **kwargs: Any) -> LoadJobOutcome:
        self.load_calls.append(kwargs)
        return self.load_return


def _s1_success(expected_hour: datetime) -> IngestResult:
    return IngestResult(
        hour=expected_hour.strftime("%Y-%m-%d-%H"),
        expected_hour=expected_hour,
        ingest_run_id="run_1a",
        trigger="schedule",
        started_at=expected_hour + timedelta(hours=1),
        finished_at=expected_hour + timedelta(hours=1, seconds=30),
        outcome="success",
        failure_mode=None,
        bytes_downloaded=2_000_000,
        lines_read=12_345,
        parquet_rows=12_345,
        gcs_uri=_GCS_URI,
        error_message=None,
    )


def test_fm13_pre_flight_refuses_load_four_days_old() -> None:
    now = datetime(2026, 12, 7, 11, tzinfo=UTC)
    expected_hour = now - timedelta(days=4)  # older than 3-day expiration
    s1 = _s1_success(expected_hour)
    bq = _FakeBQ()

    s2 = load_hour(
        gcs_uri=_GCS_URI,
        expected_hour=expected_hour,
        ingest_run_id=s1.ingest_run_id,
        parquet_rows=s1.parquet_rows or 0,
        raw_table_fqn=_RAW_TABLE,
        bq_client=bq,
        now=now,
        labels={"component": "ingest", "env": "dev"},
    )

    # FM-13: pre-flight REFUSED the load — load_parquet_from_gcs never ran.
    assert bq.load_calls == [], (
        f"FM-13: s2 must not issue the load job when the partition would "
        f"expire on arrival; got {len(bq.load_calls)} load call(s)."
    )
    assert s2.outcome == "failed"
    assert s2.failure_mode == "FM-13"
    assert s2.bq_load_job_id is None
    assert s2.rows_loaded is None

    # And the assembled audit row carries the same signal.
    row = assemble_audit_row(s1, s2, prior_attempts=[])
    assert row.outcome == "failed"
    assert row.failure_mode == "FM-13"
    assert row.rows_loaded is None
    assert row.bq_load_job_id is None
