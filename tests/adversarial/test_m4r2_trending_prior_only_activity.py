"""R2 attempt 2 — mart_trending_repos emits a row for a repo whose
only activity in the 14-day window landed in the PRIOR 7-day window.

Target: contract §5.3 (trending mart). Contract defines stars_7d
as the trailing-7-day count ending as_of_date, and stars_delta_wow
as that minus the prior 7-day count. It does NOT say "exclude
repos with zero current-window activity." A naive implementation
could HAVING stars_7d > 0 or INNER-JOIN only on current-window
daily_counts, in which case a repo that went dark this week but
had activity last week would silently disappear — the WoW delta
would be unobservable for exactly the repos whose drop-off is
most interesting.

Red-team note: the hook forbids writing dbt unit tests; this is a
static-SQL assertion on mart_trending_repos.sql. It verifies:

  1. The daily_counts filter spans the FULL 14-day window
     (date_sub(as_of, interval 13 day) .. as_of), so prior-only
     events enter the aggregate.
  2. The final SELECT has no HAVING / WHERE that would gate the
     row on stars_7d > 0 or similar.

Outcome: no-break. The mart's window literal is `13 day` and
there's no post-aggregation filter on the current-window counts.
"""

from __future__ import annotations

import re
from pathlib import Path

_MART = (
    Path(__file__).resolve().parents[2]
    / "dbt"
    / "models"
    / "marts"
    / "mart_trending_repos.sql"
)


def test_mart_trending_repos_window_covers_prior_week() -> None:
    sql = _MART.read_text(encoding="utf-8")
    # The daily_counts CTE must filter on a 14-day window
    # (interval 13 day → inclusive 14 calendar days). An
    # interval of 6 would miss the prior-7 bucket entirely.
    assert re.search(
        r"interval\s+13\s+day",
        sql,
        re.IGNORECASE,
    ), (
        "mart_trending_repos must scan a 14-day window so repos "
        "with activity only in the prior 7-day sub-window still "
        "aggregate into stars_delta_wow (contract §5.3)."
    )
    # And no HAVING / WHERE gates the final projection on counts.
    # Scan the file for suspicious having/where clauses on the
    # measure columns.
    for pattern in (
        r"having\s+stars_7d",
        r"where\s+stars_7d",
        r"having\s+prs_opened_7d",
    ):
        assert not re.search(pattern, sql, re.IGNORECASE), (
            f"mart_trending_repos must not gate rows on `{pattern}` — "
            "a repo whose current-week count is 0 but prior-week "
            "count is nonzero still carries a meaningful WoW delta."
        )
