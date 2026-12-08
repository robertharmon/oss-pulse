"""Red tests for chain assembly: merge s1 + s2 into one audit row.

Covers:
- data_contract.md §4.5 (``raw_ingest_audit`` grain + column semantics)
- data_contract.md §4.6 FM-13 (pre-flight refusal; load metadata stays None)
- data_contract.md §4.6 FM-14 (post-load reconciliation; load metadata IS
  populated so the operator can see the load happened)
- data_contract.md §3.3 (retry rule; attempt counting threaded through)

Tests ``merge_s1_s2`` and ``assemble_audit_row`` from
``osp_ingest.chain``. ``build_audit_row`` and ``compute_attempt_number``
have their own test file (``test_raw_ingest_audit.py``); here we only
check that chain-level assembly threads them correctly.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from osp_ingest.chain import assemble_audit_row, merge_s1_s2
from osp_ingest.raw_ingest_audit import AuditRow
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import IngestResult
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result

# -----------------------------------------------------------------------------
# Factories — build valid dataclasses with sensible defaults so each test
# tweaks only what it exercises.
# -----------------------------------------------------------------------------

_HOUR_STR = "2026-12-07-10"
_EXPECTED_HOUR = datetime(2026, 12, 7, 10, tzinfo=UTC)
_STARTED_AT = datetime(2026, 12, 7, 11, 0, 5, tzinfo=UTC)
_FINISHED_AT = datetime(2026, 12, 7, 11, 0, 42, tzinfo=UTC)


def _make_s1(**overrides: Any) -> IngestResult:
    """Build a successful s1 ``IngestResult``; override any field."""
    defaults: dict[str, Any] = {
        "hour": _HOUR_STR,
        "expected_hour": _EXPECTED_HOUR,
        "ingest_run_id": "run_default",
        "trigger": "schedule",
        "started_at": _STARTED_AT,
        "finished_at": _FINISHED_AT,
        "outcome": "success",
        "failure_mode": None,
        "bytes_downloaded": 2_000_000,
        "lines_read": 12_345,
        "parquet_rows": 12_345,
        "gcs_uri": "gs://osp-raw-events-dev/2026/12/07/10.parquet",
        "error_message": None,
    }
    defaults.update(overrides)
    return IngestResult(**defaults)


def _make_s2(**overrides: Any) -> S2Result:
    """Build a successful s2 ``S2Result``; override any field."""
    defaults: dict[str, Any] = {
        "outcome": "success",
        "failure_mode": None,
        "bq_load_job_id": "job_default",
        "rows_loaded": 12_345,
        "error_message": None,
    }
    defaults.update(overrides)
    return S2Result(**defaults)


# -----------------------------------------------------------------------------
# merge_s1_s2 — pure override logic
# -----------------------------------------------------------------------------


class TestMergeS1S2:
    """``merge_s1_s2`` picks which ``IngestResult`` the audit row sees."""

    def test_s2_none_with_s1_success_returns_s1_unchanged(self) -> None:
        s1 = _make_s1()
        result = merge_s1_s2(s1, None)
        assert result == s1
        # Identity: nothing was replaced, so no new instance allocated.
        assert result is s1

    def test_s2_none_with_s1_failure_returns_s1_unchanged(self) -> None:
        s1 = _make_s1(
            outcome="failed",
            failure_mode="FM-01",
            bytes_downloaded=None,
            lines_read=None,
            parquet_rows=None,
            gcs_uri=None,
            error_message="hour not published",
        )
        result = merge_s1_s2(s1, None)
        assert result == s1
        assert result is s1

    def test_s2_success_returns_s1_unchanged(self) -> None:
        # Per the stub docstring: s2's bq_load_job_id / rows_loaded are threaded
        # in via ``build_audit_row`` kwargs, NOT by rewriting the IngestResult.
        s1 = _make_s1()
        s2 = _make_s2(bq_load_job_id="job_abc", rows_loaded=12_345)
        result = merge_s1_s2(s1, s2)
        assert result == s1
        assert result is s1

    def test_s2_fm13_overrides_outcome_and_preserves_s1_io(self) -> None:
        s1 = _make_s1(
            bytes_downloaded=2_222_222,
            lines_read=11_111,
            parquet_rows=11_111,
            gcs_uri="gs://osp-raw-events-dev/2026/12/07/10.parquet",
        )
        s2 = _make_s2(
            outcome="failed",
            failure_mode="FM-13",
            bq_load_job_id=None,
            rows_loaded=None,
            error_message="partition would expire",
        )
        result = merge_s1_s2(s1, s2)

        assert result.outcome == "failed"
        assert result.failure_mode == "FM-13"
        assert result.error_message == "partition would expire"
        # s1's I/O metadata is PRESERVED so the audit row shows s2 broke it.
        assert result.bytes_downloaded == 2_222_222
        assert result.lines_read == 11_111
        assert result.parquet_rows == 11_111
        assert result.gcs_uri == "gs://osp-raw-events-dev/2026/12/07/10.parquet"

    def test_s2_fm14_overrides_outcome_and_preserves_s1_io(self) -> None:
        s1 = _make_s1(
            bytes_downloaded=2_222_222,
            lines_read=12_345,
            parquet_rows=12_345,
            gcs_uri="gs://osp-raw-events-dev/2026/12/07/10.parquet",
        )
        s2 = _make_s2(
            outcome="failed",
            failure_mode="FM-14",
            bq_load_job_id="job_xyz",
            rows_loaded=12_300,
            error_message="parquet_rows=12345 != rows_loaded=12300",
        )
        result = merge_s1_s2(s1, s2)

        assert result.outcome == "failed"
        assert result.failure_mode == "FM-14"
        assert result.error_message == "parquet_rows=12345 != rows_loaded=12300"
        assert result.bytes_downloaded == 2_222_222
        assert result.lines_read == 12_345
        assert result.parquet_rows == 12_345
        assert result.gcs_uri == "gs://osp-raw-events-dev/2026/12/07/10.parquet"

    def test_s2_failure_error_message_replaces_not_merges(self) -> None:
        # s1 succeeded (error_message is None), s2 fails with its own message.
        # The merged error_message is s2's; the None from s1 does NOT win.
        s1 = _make_s1(error_message=None)
        s2 = _make_s2(
            outcome="failed",
            failure_mode="FM-13",
            bq_load_job_id=None,
            rows_loaded=None,
            error_message="partition would expire",
        )
        result = merge_s1_s2(s1, s2)
        assert result.error_message == "partition would expire"

    def test_override_branch_returns_new_instance(self) -> None:
        # Frozen-dataclass invariant: when an override happened, the returned
        # object is a NEW instance (dataclasses.replace), not s1_result.
        s1 = _make_s1()
        s2 = _make_s2(
            outcome="failed",
            failure_mode="FM-13",
            bq_load_job_id=None,
            rows_loaded=None,
            error_message="partition would expire",
        )
        result = merge_s1_s2(s1, s2)
        assert result is not s1


# -----------------------------------------------------------------------------
# assemble_audit_row — threads merge + compute_attempt_number + build_audit_row
# -----------------------------------------------------------------------------


class TestAssembleAuditRow:
    """``assemble_audit_row`` produces the final ``AuditRow`` for one attempt."""

    def test_happy_path_both_stages_succeed(self) -> None:
        s1 = _make_s1(outcome="success", failure_mode=None)
        s2 = _make_s2(
            outcome="success",
            failure_mode=None,
            bq_load_job_id="job_abc",
            rows_loaded=12_345,
        )
        row = assemble_audit_row(s1, s2, prior_attempts=[])

        assert row.outcome == "success"
        assert row.failure_mode is None
        assert row.bq_load_job_id == "job_abc"
        assert row.rows_loaded == 12_345
        # No prior attempts, trigger=schedule => attempt 1.
        assert row.attempt_number == 1

    def test_fm13_path_load_metadata_is_none(self) -> None:
        s1 = _make_s1(parquet_rows=11_111)
        s2 = _make_s2(
            outcome="failed",
            failure_mode="FM-13",
            bq_load_job_id=None,
            rows_loaded=None,
            error_message="partition would expire",
        )
        row = assemble_audit_row(s1, s2, prior_attempts=[])

        assert row.outcome == "failed"
        assert row.failure_mode == "FM-13"
        assert row.bq_load_job_id is None
        assert row.rows_loaded is None
        assert row.error_message == "partition would expire"
        # s1's parquet_rows survives into the audit row for debuggability.
        assert row.parquet_rows == 11_111

    def test_fm14_path_load_metadata_is_populated(self) -> None:
        # FM-14 distinguishes itself from FM-13 at the audit-row level: the
        # load call DID happen, just didn't match the source row count.
        s1 = _make_s1(parquet_rows=12_345)
        s2 = _make_s2(
            outcome="failed",
            failure_mode="FM-14",
            bq_load_job_id="job_xyz",
            rows_loaded=12_300,
            error_message="parquet_rows=12345 != rows_loaded=12300",
        )
        row = assemble_audit_row(s1, s2, prior_attempts=[])

        assert row.outcome == "failed"
        assert row.failure_mode == "FM-14"
        assert row.bq_load_job_id == "job_xyz"
        assert row.rows_loaded == 12_300

    def test_s1_failure_s2_none(self) -> None:
        # s1 never got far enough to upload — I/O columns are None.
        s1 = _make_s1(
            outcome="failed",
            failure_mode="FM-01",
            bytes_downloaded=None,
            lines_read=None,
            parquet_rows=None,
            gcs_uri=None,
            error_message="hour not published",
        )
        row = assemble_audit_row(s1, None, prior_attempts=[])

        assert row.outcome == "failed"
        assert row.failure_mode == "FM-01"
        assert row.bq_load_job_id is None
        assert row.rows_loaded is None
        assert row.parquet_rows is None
        assert row.gcs_uri is None

    def test_http_status_threaded_through(self) -> None:
        s1 = _make_s1(outcome="failed", failure_mode="FM-05")
        row_with = assemble_audit_row(s1, None, prior_attempts=[], http_status=404)
        assert row_with.http_status == 404

        row_without = assemble_audit_row(s1, None, prior_attempts=[])
        assert row_without.http_status is None

    def test_attempt_number_scheduled_retry_counts_prior_failed_schedule(
        self,
    ) -> None:
        # §3.3: scheduled failure attempt_number = 1 + failed schedule
        # attempts since last success. One prior failed schedule => this is 2.
        prior = AuditRow(
            ingest_run_id="run_prev",
            event_hour=_EXPECTED_HOUR,
            trigger="schedule",
            attempt_number=1,
            started_at=datetime(2026, 12, 7, 11, 0, 0, tzinfo=UTC),
            finished_at=datetime(2026, 12, 7, 11, 0, 30, tzinfo=UTC),
            outcome="failed",
            failure_mode="FM-01",
            http_status=404,
            bytes_downloaded=None,
            lines_read=None,
            parquet_rows=None,
            rows_loaded=None,
            gcs_uri=None,
            bq_load_job_id=None,
            error_message="hour not published",
        )
        s1 = _make_s1(
            trigger="schedule",
            outcome="failed",
            failure_mode="FM-01",
            bytes_downloaded=None,
            lines_read=None,
            parquet_rows=None,
            gcs_uri=None,
            error_message="hour not published",
        )
        row = assemble_audit_row(s1, None, prior_attempts=[prior])
        # 1 prior failed scheduled attempt + this attempt = 2.
        assert row.attempt_number == 2

    def test_attempt_number_replay_is_always_one(self) -> None:
        # §4.5: "1 for replay and backfill" regardless of prior attempts.
        prior_rows = [
            AuditRow(
                ingest_run_id=f"run_prev_{i}",
                event_hour=_EXPECTED_HOUR,
                trigger="schedule",
                attempt_number=i + 1,
                started_at=datetime(2026, 12, 7, 11, i, 0, tzinfo=UTC),
                finished_at=datetime(2026, 12, 7, 11, i, 30, tzinfo=UTC),
                outcome="failed",
                failure_mode="FM-01",
                http_status=404,
                bytes_downloaded=None,
                lines_read=None,
                parquet_rows=None,
                rows_loaded=None,
                gcs_uri=None,
                bq_load_job_id=None,
                error_message="hour not published",
            )
            for i in range(3)
        ]
        s1 = _make_s1(trigger="replay", outcome="success")
        s2 = _make_s2(outcome="success", bq_load_job_id="job_r", rows_loaded=99)
        row = assemble_audit_row(s1, s2, prior_attempts=prior_rows)
        assert row.attempt_number == 1

    def test_full_field_pass_through(self) -> None:
        # Every s1 field threads into the audit row; s2's load metadata
        # fills the two load-only fields. Build an expected AuditRow and
        # assert full equality so any field drift is caught.
        expected_hour = datetime(2026, 12, 7, 10, tzinfo=UTC)
        started = datetime(2026, 12, 7, 11, 0, 5, tzinfo=UTC)
        finished = datetime(2026, 12, 7, 11, 0, 42, tzinfo=UTC)
        s1 = _make_s1(
            hour="2026-12-07-10",
            expected_hour=expected_hour,
            ingest_run_id="run_42",
            trigger="schedule",
            started_at=started,
            finished_at=finished,
            outcome="success",
            failure_mode=None,
            bytes_downloaded=1_234_567,
            lines_read=50_000,
            parquet_rows=50_000,
            gcs_uri="gs://b/x.parquet",
            error_message=None,
        )
        s2 = _make_s2(
            outcome="success",
            failure_mode=None,
            bq_load_job_id="job_pass",
            rows_loaded=50_000,
            error_message=None,
        )
        row = assemble_audit_row(s1, s2, prior_attempts=[], http_status=200)

        expected = AuditRow(
            ingest_run_id="run_42",
            event_hour=expected_hour,
            trigger="schedule",
            attempt_number=1,  # no prior attempts
            started_at=started,
            finished_at=finished,
            outcome="success",
            failure_mode=None,
            http_status=200,
            bytes_downloaded=1_234_567,
            lines_read=50_000,
            parquet_rows=50_000,
            rows_loaded=50_000,
            gcs_uri="gs://b/x.parquet",
            bq_load_job_id="job_pass",
            error_message=None,
        )
        assert row == expected
