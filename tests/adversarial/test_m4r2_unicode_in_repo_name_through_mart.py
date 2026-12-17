"""R2 attempt 1 — Unicode in repo_name survives dim_repos → mart.

Target: contract §4.6 (real-data edge cases round-trip) crossed with
§5.3 (mart_trending_repos emits repo_name). Session 28's splitlines
bug caught this class at the ingest seam; this is the dbt-join
analogue.

Red-team note: the hook (scripts/lock_paths_hook.py) forbids this
agent from writing under dbt/. The ideal attempt would be a dbt
unit test with U+2028 in the given: repo_name and the same string
in expect:. Falling back to a static-SQL assertion on the mart:
if mart_trending_repos.sql applies SPLIT / TRIM / REGEXP_REPLACE
/ SUBSTR to repo_name, multi-codepoint Unicode could be mangled.

Outcome: no-break. The mart emits repos.repo_name directly;
BigQuery STRINGs are Unicode-safe.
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
_RISKY = ("SPLIT(", "REGEXP_REPLACE(", "TRIM(", "RTRIM(", "LTRIM(", "SUBSTR(")


def test_mart_trending_repos_does_not_mangle_repo_name() -> None:
    sql = _MART.read_text(encoding="utf-8")
    upper = sql.upper()
    # The mart must select `repos.repo_name` (from dim_repos) — not a
    # derived expression. The only mention of `repo_name` in the file
    # should be in the final projection.
    assert "repos.repo_name" in sql, (
        "mart_trending_repos should project `repos.repo_name` directly"
    )
    # None of the byte-mangling functions may be applied to repo_name
    # anywhere in the file (grep-style — any mention is suspicious).
    for fn in _RISKY:
        hits = [
            line for line in upper.splitlines() if fn in line and "REPO_NAME" in line
        ]
        assert hits == [], f"mart_trending_repos applies {fn} to repo_name: {hits!r}"
    # Narrower guard: the final SELECT must list repo_name with no
    # intervening function call. Find `, repos.repo_name` or
    # `repos.repo_name` on its own line.
    assert re.search(r"(^|,|\s)repos\.repo_name(\s|$|,)", sql, re.MULTILINE), (
        "mart_trending_repos must emit `repos.repo_name` unmodified "
        "so multi-codepoint Unicode (U+2028, U+2029, RTL marks) in repo "
        "names from dim_repos round-trips byte-identical to the dashboard."
    )
