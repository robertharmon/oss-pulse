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
