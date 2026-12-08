"""Red tests for the hour-loop retry pure logic (ingest/osp_ingest/hour_loop.py).

Covers:
- data_contract.md §3.3 (retry rule; availability FM-01/03/04/05 auto-retry
  up to 3 scheduled attempts, content FM-06/09/12 do NOT auto-retry).
- data_contract.md §4.5 (`raw_ingest_audit` ``trigger`` and ``outcome``
  vocabulary used by the retry decision).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from osp_ingest.hour_loop import (
    hours_to_retry,
    previous_hour,
    truncate_to_hour,
)
from osp_ingest.raw_ingest_audit import AuditRow
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import Outcome, Trigger

# Canonical "now" anchor used across the file. Scheduled runs usually fire a
# few minutes into the hour; 12:30 means ``previous_hour(now)`` == 11:00 UTC
# and the retry window is [2026-12-07 11:00, 2026-12-08 11:00).
_NOW = datetime(2026, 12, 8, 12, 30, 0, tzinfo=UTC)
_PREV_HOUR = datetime(2026, 12, 8, 11, 0, 0, tzinfo=UTC)
_WINDOW_START = datetime(2026, 12, 7, 11, 0, 0, tzinfo=UTC)
# Last hour INSIDE the 24-wide lookback (one hour before the previous hour).
_WINDOW_LAST = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)


def _make_audit_row(
    *,
    event_hour: datetime = _WINDOW_LAST,
    trigger: Trigger = "schedule",
    outcome: Outcome = "failed",
    attempt_number: int = 1,
    started_at: datetime | None = None,
    failure_mode: str | None = "FM-01",
    ingest_run_id: str = "run-x",
) -> AuditRow:
    """Build an ``AuditRow`` with sensible defaults; tests tweak only what they need."""
    if started_at is None:
        started_at = event_hour + timedelta(minutes=5)
    return AuditRow(
        ingest_run_id=ingest_run_id,
        event_hour=event_hour,
        trigger=trigger,
        attempt_number=attempt_number,
        started_at=started_at,
        finished_at=started_at + timedelta(seconds=1),
        outcome=outcome,
        failure_mode=failure_mode if outcome != "success" else None,
        http_status=None,
        bytes_downloaded=None,
        lines_read=None,
        parquet_rows=None,
        rows_loaded=None,
        gcs_uri=None,
        bq_load_job_id=None,
        error_message=None,
    )


# -----------------------------------------------------------------------------
# truncate_to_hour
# -----------------------------------------------------------------------------


class TestTruncateToHour:
    def test_mid_hour_truncates_to_top_of_hour(self) -> None:
        ts = datetime(2026, 12, 8, 12, 34, 56, 789_000, tzinfo=UTC)
        assert truncate_to_hour(ts) == datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)

    def test_already_hour_aligned_is_unchanged(self) -> None:
        ts = datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)
        assert truncate_to_hour(ts) == ts

    def test_preserves_tzinfo(self) -> None:
        ts = datetime(2026, 12, 8, 12, 34, tzinfo=UTC)
        assert truncate_to_hour(ts).tzinfo is UTC


# -----------------------------------------------------------------------------
# previous_hour
# -----------------------------------------------------------------------------


class TestPreviousHour:
    def test_mid_hour_now_gives_previous_top_of_hour(self) -> None:
        now = datetime(2026, 12, 8, 12, 34, tzinfo=UTC)
        assert previous_hour(now) == datetime(2026, 12, 8, 11, 0, tzinfo=UTC)

    def test_exact_hour_boundary_returns_the_hour_that_just_completed(self) -> None:
        # At exactly 12:00, the hour "just completed" is 11:00, not 12:00.
        # The 12:00 bucket won't be published by GH Archive until ~13:00.
        now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)
        assert previous_hour(now) == datetime(2026, 12, 8, 11, 0, 0, tzinfo=UTC)

    def test_preserves_tzinfo(self) -> None:
        now = datetime(2026, 12, 8, 12, 34, tzinfo=UTC)
        assert previous_hour(now).tzinfo is UTC


# -----------------------------------------------------------------------------
# hours_to_retry
# -----------------------------------------------------------------------------


def _window_hours() -> list[datetime]:
    """The 24 hours in the default window, oldest first: [07 11:00 .. 08 10:00]."""
    return [_WINDOW_START + timedelta(hours=i) for i in range(24)]


class TestHoursToRetry:
    def test_empty_audit_rows_returns_all_24_window_hours(self) -> None:
        # Window is [2026-12-07 11:00, 2026-12-08 11:00); previous hour
        # 2026-12-08 11:00 is NOT in the retry list (caller ingests it fresh).
        result = hours_to_retry(now=_NOW, audit_rows=[])
        assert result == _window_hours()
        assert len(result) == 24
        assert _PREV_HOUR not in result

    def test_hour_with_success_schedule_is_excluded(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [_make_audit_row(event_hour=hour, trigger="schedule", outcome="success")]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result
        assert len(result) == 23

    def test_hour_with_success_replay_is_excluded(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [_make_audit_row(event_hour=hour, trigger="replay", outcome="success")]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result
        assert len(result) == 23

    def test_hour_with_success_backfill_is_excluded(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [_make_audit_row(event_hour=hour, trigger="backfill", outcome="success")]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result
        assert len(result) == 23

    def test_three_failed_schedule_attempts_hits_cap_and_excludes(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                attempt_number=i + 1,
                started_at=hour + timedelta(minutes=5 * (i + 1)),
            )
            for i in range(3)
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result

    def test_two_failed_schedule_attempts_is_under_cap_and_included(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                attempt_number=i + 1,
                started_at=hour + timedelta(minutes=5 * (i + 1)),
            )
            for i in range(2)
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour in result

    def test_three_failed_replay_attempts_do_not_count_toward_cap(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="replay",
                outcome="failed",
                attempt_number=1,
                started_at=hour + timedelta(minutes=5 * (i + 1)),
            )
            for i in range(3)
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        # Only schedule failures count toward the 3-cap; replay failures
        # don't, so the hour still qualifies for a scheduled retry.
        assert hour in result

    def test_successful_replay_wins_over_two_failed_schedule_attempts(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                started_at=hour + timedelta(minutes=5),
            ),
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                started_at=hour + timedelta(minutes=10),
            ),
            _make_audit_row(
                event_hour=hour,
                trigger="replay",
                outcome="success",
                started_at=hour + timedelta(minutes=15),
            ),
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result

    @pytest.mark.failure_mode("FM-06")
    def test_fm06_content_failure_excludes_hour(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                failure_mode="FM-06",
            )
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        # Content failures reproduce deterministically — need a fix + manual
        # replay, so the auto-loop must leave the hour alone.
        assert hour not in result

    @pytest.mark.failure_mode("FM-09")
    def test_fm09_content_failure_excludes_hour(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                failure_mode="FM-09",
            )
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result

    @pytest.mark.failure_mode("FM-12")
    def test_fm12_content_failure_excludes_hour(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                failure_mode="FM-12",
            )
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result

    def test_fm01_availability_failure_one_attempt_is_included(self) -> None:
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                failure_mode="FM-01",
            )
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        # 1 failed scheduled availability attempt < 3 cap, no success,
        # not a content failure → retry.
        assert hour in result

    def test_rows_outside_lookback_window_are_ignored(self) -> None:
        # 26 hours before _PREV_HOUR → outside the 24-wide window.
        outside = _PREV_HOUR - timedelta(hours=26)
        rows = [
            _make_audit_row(
                event_hour=outside,
                trigger="schedule",
                outcome="success",
            )
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        # Outside-window success rows neither appear in the list nor
        # cause any in-window hour to be skipped.
        assert outside not in result
        assert result == _window_hours()

    def test_previous_hour_is_never_in_result_even_with_no_rows(self) -> None:
        result = hours_to_retry(now=_NOW, audit_rows=[])
        assert _PREV_HOUR not in result

    def test_result_is_chronologically_ordered_oldest_first(self) -> None:
        # Exclude three hours and assert the remaining 21 are sorted ascending.
        excluded_offsets = [2, 10, 18]
        rows = [
            _make_audit_row(
                event_hour=_WINDOW_START + timedelta(hours=off),
                trigger="schedule",
                outcome="success",
            )
            for off in excluded_offsets
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert len(result) == 21
        assert result == sorted(result)

    def test_lookback_hours_override_shrinks_window(self) -> None:
        result = hours_to_retry(now=_NOW, audit_rows=[], lookback_hours=6)
        # 6-hour window ending at _PREV_HOUR → [_PREV_HOUR - 6h, _PREV_HOUR).
        assert len(result) <= 6
        for hour in result:
            assert hour >= _PREV_HOUR - timedelta(hours=6)
            assert hour < _PREV_HOUR

    def test_mixed_availability_failures_three_scheduled_hit_cap(self) -> None:
        # FM-01 and FM-03 are both availability modes; each failed
        # scheduled attempt counts toward the 3-cap regardless of mode.
        hour = _WINDOW_START + timedelta(hours=5)
        modes = ["FM-01", "FM-03", "FM-01"]
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                failure_mode=mode,
                attempt_number=i + 1,
                started_at=hour + timedelta(minutes=5 * (i + 1)),
            )
            for i, mode in enumerate(modes)
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        assert hour not in result

    def test_success_resets_schedule_failure_counter(self) -> None:
        # Attempts in order: fail, fail, success, fail.
        # "Since its last success" → only the final 1 failure counts;
        # 1 < 3 → the hour IS included.
        hour = _WINDOW_START + timedelta(hours=5)
        rows = [
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                started_at=hour + timedelta(minutes=5),
            ),
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                started_at=hour + timedelta(minutes=10),
            ),
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="success",
                started_at=hour + timedelta(minutes=15),
            ),
            _make_audit_row(
                event_hour=hour,
                trigger="schedule",
                outcome="failed",
                started_at=hour + timedelta(minutes=20),
            ),
        ]
        result = hours_to_retry(now=_NOW, audit_rows=rows)
        # Spec reading: the rule caps failures "since its last success".
        # But §3.3 also says an hour with ANY success is done. The two
        # clauses tension when a later failure comes after a success:
        # we follow the contract_notes instruction that this is the
        # "counter resets on success" case and the hour IS re-tried.
        assert hour in result


# -----------------------------------------------------------------------------
# Silence mypy about unused helpers import noise in stub mode.
# -----------------------------------------------------------------------------


def _unused_sentinel() -> Any:  # pragma: no cover - keeps mypy strict happy
    return None
