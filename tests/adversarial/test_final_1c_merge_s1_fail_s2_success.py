"""Final round attempt 1c — s2 "success" without s1 success.

Target: ``merge_s1_s2`` composition invariant (chain.py docstring). In
theory the orchestrator never calls s2 after s1 failure — but
``merge_s1_s2`` is a pure function on two dataclasses, so the type
system can't prove the invariant. We prove it here: passing an s1 that
failed together with an s2 that succeeded must NOT poison the audit
row with ``outcome='success'``.

Realistic input: a future refactor accidentally calls s2 in an error
branch, or a test harness builds hand-crafted fixtures in the wrong
order. The merge function's single guardrail is the only thing keeping
``raw_ingest_audit`` honest.
"""

from __future__ import annotations

from datetime import UTC, datetime

from osp_ingest.chain import merge_s1_s2
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import IngestResult
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result


def test_merge_does_not_promote_s1_failure_to_success() -> None:
    expected_hour = datetime(2026, 12, 7, 10, tzinfo=UTC)
    s1_failed = IngestResult(
        hour="2026-12-07-10",
        expected_hour=expected_hour,
        ingest_run_id="run_1c",
        trigger="schedule",
        started_at=expected_hour,
        finished_at=expected_hour,
        outcome="failed",
        failure_mode="FM-01",
        bytes_downloaded=None,
        lines_read=None,
        parquet_rows=None,
        gcs_uri=None,
        error_message="upstream 503",
    )
    s2_success = S2Result(
        outcome="success",
        failure_mode=None,
        bq_load_job_id="job_shouldnt_exist",
        rows_loaded=12_345,
        error_message=None,
    )

    merged = merge_s1_s2(s1_failed, s2_success)

    # The merge must NOT silently promote an s1 failure to success just
    # because the (impossible) s2 result says "success". Per chain.py
    # docstring: "s2_result.outcome == 'success' -> Return s1_result
    # unchanged." That's exactly what preserves honesty here.
    assert merged.outcome == "failed", (
        f"merge_s1_s2 must preserve s1 failure when fed a bogus s2=success; "
        f"got {merged.outcome!r}. An audit row carrying success here would "
        "mask an s1 outage."
    )
    assert merged.failure_mode == "FM-01"
    assert merged.error_message == "upstream 503"
    # And s1's (none) I/O metadata is unchanged.
    assert merged.parquet_rows is None
    assert merged.gcs_uri is None
