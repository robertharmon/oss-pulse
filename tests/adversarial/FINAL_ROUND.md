# Final red-team round (pre-cutover)

End-of-build adversarial probe for M7 per
`docs/final_red_team_plan.md` and `docs/ways_of_working.md` §4. One
attempt = one target (FM-id / clause), one commit, one test under
`tests/adversarial/`. A failing test is a **genuine break** and stays
as `xfail(strict=True)`; a passing test is a **no-break** and stays as
a regression.

Round ends after **3 consecutive no-breaks** (stop rule).

Scope: this is the **pre-cutover-writable** slice of the plan's 14
attempts — the 8 that don't need live BigQuery or a real Discord
webhook. The remaining 6 land during the cutover smoke stage.

## Attempts

| # | Target (FM-nn / clause) | Scenario | Outcome | Bug (if break) |
|---|---|---|---|---|
| 1a | FM-13 (§4.6) | `IngestResult` with `expected_hour` 4 days in the past fed to `load_hour`. `load_parquet_from_gcs` must never be called; assembled audit row must report `outcome='failed'`, `failure_mode='FM-13'`, `rows_loaded=None`, `bq_load_job_id=None`. | no-break | — |
| 1b | FM-14 (§4.6) | `s1.parquet_rows=12345` vs `LoadJobOutcome(rows_loaded=12300)`. Chain's `assemble_audit_row` must carry `failure_mode='FM-14'` AND populate `bq_load_job_id='job_fm14'` and `rows_loaded=12300` (the load ran — FM-14 is a post-load signal, unlike FM-13). | no-break | — |
| 1c | `chain.merge_s1_s2` composition invariant | Pass `s1_result.outcome='failed'` together with `s2_result.outcome='success'`. The merge must return the s1 failure unchanged — an impossible success branch must not poison the audit row. | no-break | — |

Round stopped after **3 consecutive no-breaks** per
`docs/ways_of_working.md` §4.

## Skipped — deferred to cutover smoke stage

These five attempts remain unexecuted; they need resources that aren't
reachable from a pytest process (live dev BigQuery, real Discord
webhook, Pub/Sub kill-switch wiring). They land during the cutover
smoke stage.

| Plan ref | Target | Why deferred |
|---|---|---|
| §2.3 3a | FM-17 — dbt incremental skipping a late partition | Needs dbt + dev BQ. |
| §2.3 3b | §4.2 staging dedup against raw ∪ backfill-twin | Needs dbt + dev BQ. |
| §2.4 4a | §5.3 `mart_trending_repos` with a deleted/renamed repo | Needs dbt + dev BQ. |
| §2.4 4b | §5.4 `mart_language_share` mid-week cache rename | Needs dbt + dev BQ. |
| §2.5 5b | Dashboard query during `TRUNCATE` in progress | Needs live BQ timing. |
| §2.6 6b | Discord webhook 429 burst | Needs real webhook. |
| §2.6 6c | Kill-switch alongside in-flight alert | Needs Pub/Sub wiring. |

## Not executed — gated by the 3-no-break stop rule

The plan listed these as pre-cutover-writable attempts (5 remaining
after the three no-breaks above fired the stop rule). They are **not
attempted this round** by rule; if the cutover smoke stage surfaces
reason to extend the round, they are the first candidates.

| Plan ref | Target | Scenario |
|---|---|---|
| §2.2 2a | §4.5 `error_message` "Never contains credentials" | s2 failure whose `error_message` carries a (fake) SA key; audit row + `log_outcome` must not leak it. |
| §2.2 2b | §3.3 attempt-counting semantics | 1,000 prior audit rows for one hour; `compute_attempt_number` must return a bounded int (~900+). |
| §2.5 5a | §3 "fall back once to the day before" | Snapshot mart missing yesterday's `as_of_date` partition. |
| §2.5 5c | `_render_section` boundary vs missing GCP secret | `OSP_DASHBOARD_MODE=live` with no `[gcp_service_account]` TOML; no stack trace, warning per chart. |
| §2.6 6a | `reshape_alert_to_discord` on missing `policy_name` | Cloud Monitoring payload with `policy_name` omitted; graceful "(unknown)" fallback, not `KeyError`. |
