"""Hour-loop retry logic for the ingest Cloud Run entry.

Each scheduled run ingests the previous hour, and *also* retries every
hour from the preceding 24 that needs one. This module owns the pure
logic — "which hours from the window need a retry on this run?" —
given a list of ``raw_ingest_audit`` rows for that window.

The Cloud Run entrypoint (iterates this list, runs s1 + s2 + chain for
each, writes audit rows) and the BQ reader that fetches the window's
audit rows via ``tabledata.list`` both land in a later PR once dev BQ
is reachable.

**The retry rule, from data_contract.md §3.3:**

> Each scheduled run ingests the previous hour, and also retries every
> hour from the last 24 that has no success and fewer than 3 failed
> scheduled attempts since its last success.

- An hour with **any** success (schedule, replay, or backfill) is done.
- A hour with a **content failure** (FM-06, FM-09, FM-12) is NOT auto-
  retried — content failures reproduce deterministically and need a
  code fix + manual replay (contract §3.3's content-failure clause).
- Otherwise: count failed *scheduled* attempts; retry if < 3.

The "previous hour" that every scheduled run ingests fresh is NOT in
this function's return value — the caller handles it as its first step
regardless. This function returns only the *additional* hours to retry.

Spec:
- data_contract.md §3.3 (retry rule, availability vs content)
- data_contract.md §4.5 (``raw_ingest_audit`` grain + ``trigger``)
"""

from __future__ import annotations

from datetime import datetime, timedelta

from osp_ingest.raw_ingest_audit import AuditRow

# Content failures reproduce on every attempt. The auto-retry loop
# skips an hour that has even one content-failure attempt: a fix is
# needed first, then a manual replay. (Contract §3.3 content-failure
# clause.)
CONTENT_FAILURE_MODES: frozenset[str] = frozenset({"FM-06", "FM-09", "FM-12"})

# Default retry-window size. 24 past hours before the "previous hour"
# that this scheduled run ingests fresh.
_DEFAULT_LOOKBACK_HOURS = 24

# Max failed scheduled attempts before auto-retries stop. Contract §3.3.
_MAX_FAILED_SCHEDULE_ATTEMPTS = 3


def truncate_to_hour(ts: datetime) -> datetime:
    """Return ``ts`` truncated to the top of its hour, preserving tzinfo."""
    return ts.replace(minute=0, second=0, microsecond=0)


def previous_hour(now: datetime) -> datetime:
    """The hour-aligned timestamp the current scheduled run will ingest fresh.

    Equivalent to ``truncate_to_hour(now) - 1h``. Pulled out as its own
    function so the entrypoint has a single named thing to call for "the
    hour I'm here to ingest."
    """
    return truncate_to_hour(now) - timedelta(hours=1)


def hours_to_retry(
    *,
    now: datetime,
    audit_rows: list[AuditRow],
    lookback_hours: int = _DEFAULT_LOOKBACK_HOURS,
) -> list[datetime]:
    """Return hours in the retry window that need a retry on this run.

    The returned list is in **chronological order** (oldest first) so
    the caller retries oldest-missing first — gives the daily build the
    smallest catch-up window if the run is time-limited.

    Does NOT include ``previous_hour(now)``: the caller always ingests
    that one fresh regardless of this list.

    Retry criteria, per contract §3.3:
    - The hour has NO success-outcome row (schedule, replay, or backfill
      counts as a success).
    - The hour has NO content-failure row (``failure_mode`` in
      ``CONTENT_FAILURE_MODES``) — content failures need a fix + manual
      replay.
    - The hour has fewer than 3 failed *scheduled* attempts (any failure
      with ``trigger='schedule'``). Replay / backfill attempts don't
      count against this cap.

    Hours with **no audit rows at all** in the window ARE included
    (zero failed scheduled attempts < 3, no success, no content
    failure). A scheduled run that missed firing leaves no audit trace;
    the next run's retry list picks the hour up.

    ``audit_rows`` may include rows outside the window — the function
    filters by ``event_hour`` itself, so the caller's `tabledata.list`
    reader can be generous on what it returns.
    """
    prev_hour = previous_hour(now)
    window_start = prev_hour - timedelta(hours=lookback_hours)

    rows_by_hour: dict[datetime, list[AuditRow]] = {}
    for row in audit_rows:
        if window_start <= row.event_hour < prev_hour:
            rows_by_hour.setdefault(row.event_hour, []).append(row)

    result: list[datetime] = []
    cursor = window_start
    while cursor < prev_hour:
        rows = rows_by_hour.get(cursor, [])

        # Content failures reproduce deterministically — need a fix +
        # manual replay, not an auto-retry.
        if any(r.failure_mode in CONTENT_FAILURE_MODES for r in rows):
            cursor += timedelta(hours=1)
            continue

        # "Failed scheduled attempts since its last success" per §3.3.
        # Walk chronologically; each success resets the counter; each
        # schedule-trigger failure after increments it. Non-schedule
        # failures (replay/backfill) don't count toward the cap.
        ordered = sorted(rows, key=lambda r: r.started_at)
        failures_since_success = 0
        has_success = False
        for row in ordered:
            if row.outcome == "success":
                failures_since_success = 0
                has_success = True
            elif row.trigger == "schedule":
                failures_since_success += 1

        # Hit the cap: auto-retries stop; author replays by hand.
        if failures_since_success >= _MAX_FAILED_SCHEDULE_ATTEMPTS:
            cursor += timedelta(hours=1)
            continue

        # Latest state is "clean after a success" — nothing to do.
        if has_success and failures_since_success == 0:
            cursor += timedelta(hours=1)
            continue

        result.append(cursor)
        cursor += timedelta(hours=1)

    return result


__all__ = [
    "CONTENT_FAILURE_MODES",
    "hours_to_retry",
    "previous_hour",
    "truncate_to_hour",
]
