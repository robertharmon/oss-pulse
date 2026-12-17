# M4 red-team round

End-of-milestone adversarial probe at the M4 (analytical layer) seam.
Per `docs/ways_of_working.md` §4: one attempt = one target (FM-id or
contract clause), one commit, one test under `tests/adversarial/`. A
failing test is a **genuine break** and stays as `xfail(strict=True)`;
a passing test is a **no-break** and stays as a regression.

Round ends after **3 consecutive no-breaks**.

Scope note: M4 lives in dbt / BigQuery. Pytest-runnable adversarial
coverage targets the ingest-layer seam that feeds `stg_events` →
`fct_events` → marts. Where a target is dbt-only, the attempt is
skipped or recorded as a question, not forced into an unrunnable test.

## Attempts

| # | Target | Scenario | Outcome | Bug (if break) |
|---|---|---|---|---|
| 1 | FM-07 | GH Archive hour contains an event whose `type` isn't on the §4.3 whitelist (e.g., a new `WorkflowRunEvent`); ingest must pass it through verbatim, since §3.3 says the `accepted_values` warn at staging is the alarm. | no-break | — |
| 2 | §4.1 `payload` JSON nullability | `payload` is an empty JSON object `{}` for a PullRequestEvent; ingest must pass, downstream `JSON_VALUE(payload, '$.action')` → NULL → all PR flags FALSE (contract §5.1). | no-break | — |
| 3 | §5.1 flag derivation under non-string `payload.action` | `payload.action` is a JSON array (`["opened"]`) rather than a string — a shape GitHub occasionally uses on new/evolving events. Ingest must round-trip the payload bytes intact (§4.1), leaving dbt's `JSON_VALUE` to return NULL and thus every PR flag FALSE. | no-break | — |

Round stopped after 3 consecutive no-breaks.

## Round 2 (dbt layer)

End-of-M4 adversarial probe targeting the **dbt model layer** specifically
(round 1 deferred this). The red-team is restricted by
`scripts/lock_paths_hook.py` to `tests/adversarial/`, so attempts targeting
`dbt/models/` SQL are written as **pytest static-SQL assertions** on the
mart source files — a bug in the mart's SQL is a production bug, and a
regression test that reads the SQL file catches it without needing a
BigQuery connection.

| # | Target | Scenario | Outcome | Bug (if break) |
|---|---|---|---|---|
| R2-1 | §4.6 Unicode round-trip × §5.3 `mart_trending_repos.repo_name` | Static-SQL assertion: `mart_trending_repos.sql` must project `repos.repo_name` from dim_repos without any SPLIT / TRIM / REGEXP_REPLACE / SUBSTR applied to it — otherwise multi-codepoint Unicode in repo names (U+2028, U+2029, RTL marks) could be mangled on the way to the dashboard. | no-break | — |
| R2-2 | §5.3 `mart_trending_repos` prior-week visibility | Static-SQL assertion: the mart's `daily_counts` CTE must scan the full 14-day window (`interval 13 day`), and the final projection must not HAVING/WHERE-gate rows on `stars_7d > 0`. A repo that went dark this week but was active last week is exactly the WoW signal the mart exists to surface — an off-by-seven on the window or a naive row filter would silently drop it. | no-break | — |
| R2-3 | §5.5 vs §5.4 definition conflation | Static-SQL assertion: `mart_contributor_concentration.sql`'s `opens_per_actor` CTE filters strictly on `is_pr_opened`, never OR-ed with `is_pr_merged` or `is_issue_*`. §5.5 Gini is defined over PR-opens-per-actor; §5.4 language_share uses the looser "PR-touching" (opened OR merged) filter. The two live side-by-side in the marts folder; a copy-paste between them would silently change concentration's measure. | no-break | — |

Round 2 stopped after 3 consecutive no-breaks per
`docs/ways_of_working.md` §4.

**Scope note for the author:** the project's PreToolUse hook
(`scripts/lock_paths_hook.py`) restricts the `red-team` agent to
`tests/adversarial/`. The dbt-layer attempts in this round are
therefore pytest **static-SQL assertions** on the mart source files —
they catch a mart SQL regression (wrong window, wrong filter, wrong
join, or a mangling function applied to `repo_name`) without a
BigQuery connection. The ideal shape would be dbt unit tests inside
`dbt/models/marts/_unit_tests.yml` (paired fixtures with `given:` /
`expect:`); if future rounds want that, the hook's `red-team` branch
needs to be widened to include `dbt/models/**/_unit_tests.yml` and
`dbt/tests/`.

**Not attempted this round, deferred to QUESTIONS.md if revisited:**

- Empty-string `primary_language` in the cache. Contract §5.4 says
  NULL → `(unknown)` but is silent on empty string. ADR 0006's writer
  (`osp-language-prod`) is expected to normalize to NULL, so an empty
  string isn't a realistic upstream input. Flagging rather than
  forcing an unrealistic test.
- Mart compound-PK collision at day-boundary (two rows sharing
  `(as_of_date, repo_id)` from a mid-build time drift). Needs a
  running BigQuery to reproduce; the dbt `unique` test on the PK is
  the existing guard and can't be adversarially probed from a static
  SQL read.
