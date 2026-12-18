"""Final round attempt 1b — FM-14 reconciliation mismatch after load.

Target: FM-14 (data_contract.md §4.6). When s2 issues the load job and
BigQuery reports a row count that disagrees with s1's ``parquet_rows``,
the attempt is recorded ``failed`` — but the load DID happen, so the
audit row MUST carry ``bq_load_job_id`` and ``rows_loaded`` from the
actual load statistics. Dropping them would mask the signal that this
is FM-14 (post-load) rather than FM-13 (pre-flight refusal).

Realistic input: GCS eventual consistency returns a stale blob to the
BQ loader, or a partial Parquet write produced a file with fewer rows
than s1 counted. Either way, load runs, BQ returns a mismatched count,
and the audit row needs enough context to let the operator confirm the
load actually fired.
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
_GCS_URI = "gs://osp-raw-events-dev/2026/12/07/10.parquet"


@dataclass
class _FakeBQ:
    load_return: LoadJobOutcome = field(
        default_factory=lambda: LoadJobOutcome(
            bq_load_job_id="job_fm14", rows_loaded=12_300
        )
    )

    def get_partition_expiration_ms(self, table_fqn: str) -> int | None:
        return _THREE_DAYS_MS

    def load_parquet_from_gcs(self, **kwargs: Any) -> LoadJobOutcome:
        return self.load_return


def _s1_success(expected_hour: datetime, parquet_rows: int) -> IngestResult:
    return IngestResult(
        hour=expected_hour.strftime("%Y-%m-%d-%H"),
        expected_hour=expected_hour,
        ingest_run_id="run_1b",
        trigger="schedule",
        started_at=expected_hour + timedelta(hours=1),
        finished_at=expected_hour + timedelta(hours=1, seconds=30),
        outcome="success",
        failure_mode=None,
        bytes_downloaded=2_000_000,
        lines_read=parquet_rows,
        parquet_rows=parquet_rows,
        gcs_uri=_GCS_URI,
        error_message=None,
    )


def test_fm14_preserves_load_metadata_in_audit_row() -> None:
    now = datetime(2026, 12, 7, 11, tzinfo=UTC)
    expected_hour = now - timedelta(hours=1)
    s1 = _s1_success(expected_hour, parquet_rows=12_345)
    bq = _FakeBQ()  # returns rows_loaded=12_300 — mismatch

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

    assert s2.outcome == "failed"
    assert s2.failure_mode == "FM-14"
    # The load fired — its id and row count MUST be populated on s2 itself.
    assert s2.bq_load_job_id == "job_fm14"
    assert s2.rows_loaded == 12_300

    row = assemble_audit_row(s1, s2, prior_attempts=[])

    # FM-14 (unlike FM-13) means the load ran; §4.5 requires these fields
    # to carry the load's identifier and reported row count so the
    # operator can tell a post-load mismatch from a pre-flight refusal.
    assert row.outcome == "failed"
    assert row.failure_mode == "FM-14"
    assert row.bq_load_job_id == "job_fm14", (
        "FM-14 must preserve bq_load_job_id from the load that actually "
        "ran; None would make FM-14 indistinguishable from FM-13."
    )
    assert row.rows_loaded == 12_300, (
        "FM-14 must preserve rows_loaded from the load job's statistics; "
        "None would lose the signal that the load executed."
    )
    # s1's parquet_rows stays in place so the operator can see both sides
    # of the mismatch on one row.
    assert row.parquet_rows == 12_345
