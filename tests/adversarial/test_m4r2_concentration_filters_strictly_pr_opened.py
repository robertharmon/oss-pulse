"""R2 attempt 3 — mart_contributor_concentration counts strictly
is_pr_opened events, never conflated with is_pr_merged.

Target: contract §5.5. The Gini coefficient and `total_prs_opened_90d`
are defined over PR OPENS by actor. mart_language_share (§5.4) uses
a looser "PR-touching" definition (is_pr_opened OR is_pr_merged) for
distinct contributors. The two marts filter the same fct_events and
are easy to accidentally cross-pollinate — someone copying the
language_share filter into the concentration mart would change the
measure's meaning (an actor who merged but never opened would count
as an "opener"; a PR opened by A and merged by B would inflate both
actors' opens).

Red-team note: the hook forbids dbt unit tests; this is a static-SQL
assertion on the mart source. The `opens_per_actor` CTE must filter
on `is_pr_opened` alone, with no OR coupling to is_pr_merged / is_issue_*.

Outcome: no-break. The mart currently reads `where is_pr_opened`.
"""

from __future__ import annotations

import re
from pathlib import Path

_MART = (
    Path(__file__).resolve().parents[2]
    / "dbt"
    / "models"
    / "marts"
    / "mart_contributor_concentration.sql"
)


def test_concentration_filters_strictly_is_pr_opened() -> None:
    sql = _MART.read_text(encoding="utf-8")
    # Find the WHERE clause of the opens_per_actor CTE. The mart
    # must filter on `is_pr_opened` and nothing else — specifically,
    # never OR it with is_pr_merged / is_issue_opened / is_star.
    assert re.search(
        r"where\s+\n?\s*is_pr_opened\s*(\n|and\s+date\()",
        sql,
        re.IGNORECASE,
    ), (
        "mart_contributor_concentration's opens_per_actor CTE must "
        "filter on `where is_pr_opened` (contract §5.5 — Gini is "
        "defined over PR opens, not PR-touching events)."
    )
    # Explicitly guard the forbidden conflation: an OR between
    # is_pr_opened and any other flag.
    for forbidden in (
        r"is_pr_opened\s+or\s+is_pr_merged",
        r"is_pr_merged\s+or\s+is_pr_opened",
        r"is_pr_opened\s+or\s+is_issue",
    ):
        assert not re.search(forbidden, sql, re.IGNORECASE), (
            f"mart_contributor_concentration must not filter on "
            f"`{forbidden}` — that's the §5.4 PR-touching definition, "
            "not §5.5 PR-opens."
        )
