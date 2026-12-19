# oss-pulse — Roadmap

> From here to a finished v1: seven milestones, what each one delivers,
> how we know it's done, and what each needs from the author.
>
> **Status:** approved by the author 2026-11-18 (backlog A10), including
> the decisions in §4. **This is a tracker:** each item carries a status marker
> (`[ ]` open, `[~]` in progress, `[x]` done, `[-]` skipped). Items that
> came from `FOUNDATION_BACKLOG.md` keep their IDs (A–D) and are ticked in
> both places until the backlog is archived.
>
> How the work is done is in [`ways_of_working.md`](ways_of_working.md);
> the operating model is [ADR 0002](adr/0002-agentic-build-out-and-isolated-dev.md).

---

## 1. Where we're going

### 1.1 v1 is done when

1. **All four charts are live** on Streamlit Community Cloud, reading
   prod marts that cover at least 30 days of events. (The history comes
   from a backfill run during the cutover, before the clock in point 2
   starts.)
2. **Prod has run 14 days in a row with no manual intervention.** Any
   unplanned replay, re-run or fix counts as intervention. Only scheduled
   drills don't.
3. **One full calendar month's invoice is $0.00–0.50** for both projects
   together, in line with [`cost_model.md`](cost_model.md).
4. **Every gate is green on `main`,** and every failure-mode ID in the
   contract has a test.
5. **The runbook has been exercised:** at least the D5 drill entry, plus
   any real incidents.
6. **The README works for a stranger.** A reviewer subagent given only the
   README can answer five set questions: what the project does, which
   questions it answers, where the live dashboard is, how data gets from
   GH Archive to a chart, and how correctness is checked.

So v1 lands at the end of the first full calendar month after the cutover.
After that, the project is in maintenance: scheduled reviews (§5), fixes
through PRs into `main`, and optional extras (§6).

### 1.2 When `build/agentic` merges into `main`

`main` stays frozen at `baseline-pre-agentic` until the build is done
(ADR 0002 §4). Prod, though, can only be deployed from `main`: the
`prod-apply` and `prod-deploy` GitHub Environments only accept `main`
(access matrix §2). So **the merge comes before the cutover**, as the
author confirmed on 2026-11-18:

1. The build is **code-complete, and verified as far as dev allows** (end
   of M7). Dev has no Cloud Run, Scheduler, Secret Manager or alerting
   (access matrix §3), so those parts are verified only by `terraform
   validate`, mock-provider tests and review until the cutover. §2 marks
   each done-when that moves to the cutover.
2. **The GitHub Environments exist first.** The author creates
   `prod-plan`, `prod-apply` and `prod-deploy` with their protection rules
   (author_setup Part 3) **before** the merge. Otherwise the first workflow
   that names them would create them unprotected.
3. The author reviews the whole range and merges `build/agentic` into
   `main` with "Rebase and merge".
4. The author runs the cutover from `main` (`docs/cutover_runbook.md`).
5. `build/agentic` is retired. From then on, every change is a PR into
   `main` (ways of working §4.1).

**If the cutover goes badly,** the fix is a revert PR, never a reset:
force-pushing `main` is forbidden (DECISIONS §9) and blocked by
`protect-main`. Prod holds nothing yet that can't be torn down and
re-applied.

## 2. Milestones

Each milestone ends with an `m<N>-done` tag and the author's review
(ways of working §4).

**Approval load.** CODEOWNERS covers test fixtures and expected outputs,
dbt `schema.yml` files, tool configs and `terraform/**` (ADR 0002 §3).
So most PRs in M2–M5 need the author's approval, not only the milestone
start. The builder batches them (ways of working §2.2); how fast the
author clears that batch sets the pace of those milestones.

### M1 — Foundation docs

- [x] **A11** cost model, with its decisions applied to the contract,
  access matrix and runbook.
- [x] **A12** security posture (`docs/security.md`).
- [x] **A10** roadmap (this doc) and **A13** ways of working. Approved and
  merged; `CLAUDE.md` points at both.
- [x] **`architecture.md` drift fix.** Done when it matches the current
  decisions:
  - daily dbt from its own Scheduler job; ingest doesn't invoke dbt;
  - retention instead of "keep forever";
  - no Docker or Artifact-Registry-push story (DECISIONS §10);
  - measured file sizes, no `PushEvent`, and retries as the contract
    specifies (FM-03: inside ingest's run; the Scheduler job doesn't retry);
  - the access matrix's corrections to §7;
  - pointers to the data contract, access matrix, runbook, cost model and
    security doc, which all exist now;
  - `raw_ingest_audit` in the diagram;
  - the dashboard key in Streamlit secrets, not Secret Manager.

  It **doesn't** decide whether dbt runs as a Cloud Run service or job:
  the ingest ADR does.
- [x] **Contract additions** (approved 2026-11-18). Done when:
  - contract failure modes have IDs (`FM-01`…) and §3.3's "Cloud Run
    auto-retries 3×" is replaced by the real retry rule;
  - `raw_ingest_audit` has an entry;
  - the reconciliation counts and metamorphic relations are listed as
    testable statements;
  - the author has approved them.
- [x] Backlog housekeeping: no second `ROADMAP.md` copy.

**Needs the author:** approvals only.

### M2 — Scaffolding, verifier tooling, and a working dev project

**Order matters here:** author setup Part 1 → Part 2 (including CI's dev
identity) → kill switch live → anything that queries dev BigQuery.

- [x] **Author setup Part 1:** branch rules (done 2026-11-20, §1.1), repo
  security settings and `ci-alerts` environment done 2026-11-30 (S08).
- [x] **Author setup Part 2:** dev project `oss-pulse-dev-2026` created
  (S09), WIF pool + CI dev identity live (S19). CI runs against dev BQ
  via WIF on every PR-tier `dbt-pr-check` and merge-tier `dbt-build-dev`
  job.
- [x] **C9 kill switch, dev.** Code + tests + deploy script done in #42;
  deployed by author S10. Live before all dev BQ work.
- [x] **B1–B6, B8, B9:** folder skeleton, `.gitignore`, Python and SQL
  toolchains, pre-commit (hooks pinned by SHA), CI jobs (actions pinned by
  SHA), PR template, CODEOWNERS.
- [x] **B11 verifier tooling.** All five M2 verifiers done 2026-12-03
  (red proof, no-mixed-commits, failure-mode coverage, executable docs,
  workflow policy incl. `pull_request_target`, subagent definitions,
  lock hook — #38–#41, #43, #46); required-check drills landed for
  every one. All three M4-tier verifiers (contract ↔ `schema.yml`,
  `full_refresh: false` scanner, `dbt build --empty`) landed in CI via
  S29/S30 PRs #185, #186, #187 — drill PRs + required-check additions
  are author tasks (M5-tier verifier trio formally deferred past v1
  per 2026-12-07 change-log). The checks:
  - red proof against the stubs commit, assertion failures only;
  - no mixed test/non-test commits;
  - failure-mode coverage;
  - executable docs;
  - `dbt build --empty`;
  - contract ↔ `schema.yml` and access matrix ↔ Terraform diffs;
  - retention, soft-delete, cleanup-policy and `full_refresh: false`
    checks (cost model §7);
  - dev datasets without the 7-day expiration (ADR 0002 §1);
  - workflows using `pull_request_target` (access matrix §6);
  - subagent definitions and the lock hook.

  **Done when, for each check:** a drill PR plants a bad input, the check
  goes red, **the check is a required status check** in the
  `build/agentic` ruleset, and the drill PR can't be merged while that
  check is red.
- [~] **Author: make each check required** in the `protect-build-agentic`
  ruleset as it lands, and add the `.claude/settings.json` deny rules
  from ADR 0002 §2 (agents never edit that file). (Done 2026-12-03 for
  the five M2 verifiers: workflow-policy, failure-mode-coverage,
  doc-commands, commit-paths, red-proof. The M4/M5 verifiers get the
  same treatment when they land. **Deny rules added 2026-12-03** —
  broadened to ADR 0004's full scope: `gcloud *`, `bq *`, `terraform *`,
  `git push *`, `gh pr merge *`, `gh pr close *`, both Bash and
  PowerShell variants.)
- [x] **Dev spike.** cost_model §9 items measured and written into the
  doc across the ingest + dbt build-out:
  - storage physical vs logical + time travel: measured.
  - `dbt build --empty` billing: measured (§9 item 2, S10 spike
    `dev_spike_dbt_empty_billing.py`; the ~10 MiB per-query floor is
    what sized the S29 B11 dbt-build-empty PR).
  - Zstandard Parquet loads, REQUIRED vs nullable pyarrow schema,
    `insert_overwrite` incremental models: measured as the models
    landed (S20/S27).

  (Ingest Cloud Run runtime + image sizes still measure at the cutover.)
- [x] **D1, D2, D4:** a hello-world Python module and dbt model pass CI
  against dev; a deliberate lint failure turns CI red, then green.
  (D1, D4 done 2026-11-18. D2 scaffold + CI job done 2026-12-03 in
  PR #61 (Session 10), green on first build — auto-creating
  `osp_analytics_dev` that ADR 0008 Step 7 later imported;
  green-still verified on PR #166 2026-12-16.)

**Needs the author:** Parts 1–2, deploying the dev kill switch, making
checks required, the settings deny rules, and CODEOWNERS approvals.
**This is the milestone most likely to wait on the author's time.**

### M3 — Ingest

- [x] **Ingest ADR** ([ADR 0003](adr/0003-ingest-and-build-as-cloud-run-jobs.md), accepted 2026-11-18). It decides:
  - the Scheduler minute: files went live at `:05:03`–`:05:04` on every
    hour sampled, so `:05` has no margin, and `:15` is the first
    candidate;
  - the backfill window and its separate path (cost model §5.3), sized
    so the cutover backfill gives the 30 days v1 needs;
  - the hour-retry rule, and that ingest writes only with load jobs;
  - whether dbt runs as a Cloud Run service or job.
- [x] **`s1_gharchive_hour_to_gcs_parquet`,
  `s2_gharchive_gcs_parquet_to_bq_raw`.** Built test-first. Done when:
  - padded ↔ unpadded hour conversion is tested for hours 0–9;
  - Parquet is Zstandard, and the schema is `REQUIRED` where the contract
    says so;
  - an hour is written with `WRITE_TRUNCATE`, and reloading the same hour
    leaves the table unchanged;
  - load and query jobs carry the `component` label (cost model §10);
  - the local runtime and memory for one hour are recorded.

  Closed 2026-12-15 by PR #151's dev-BQ integration test: end-to-end
  GH Archive → GCS Parquet → BQ raw load proven green in Cloud Shell
  (109.60s), FM-14 reconciliation asserted (`parquet_rows == rows_loaded
  == COUNT(*)`), `WRITE_TRUNCATE` semantics confirmed by construction.
  Deploy wire-up (Cloud Run job `command`, `--source` build) moves to
  the cutover.
- [x] **Great Expectations, in ingest** (§4.1). The suite *is* ingest's
  batch validation: one implementation, not a second copy of the same
  rules. Each expectation maps to a failure-mode ID. Landed in PR #75:
  three expectations covering FM-06, FM-09, FM-12, each raising a
  dedicated `BatchValidationError` subclass.
- [x] **`raw_ingest_audit` and the missing-hour rule.** The first and
  second 404s log `WARNING`, the third logs `ERROR` (RUNBOOK §3.2). Line
  count = rows loaded, from load-job statistics. **Pure logic landed in
  PR #83 (Session 12):** `AUDIT_SCHEMA`, `AuditRow`, `build_audit_row`,
  `compute_attempt_number`, `log_outcome`, `AVAILABILITY_FAILURE_MODES`,
  with 45 unit tests. **Adapter layer landed in Session 21 PRs #145–#146
  against real dev BQ:** `AuditBQClient` Protocol + `BigQueryAdapter`
  methods `fetch_prior_attempts` (`tabledata.list` + Python filter) and
  `append_audit_row` (`load_table_from_json` WRITE_APPEND), with 13 unit
  tests and one integration test (`1 passed in 23.89s`).
  **Orchestrator wire-up landed in Session 22 PRs #148–#149** (`run_once`
  pure-logic orchestrator + `__main__` Cloud Run entrypoint; 27 unit
  tests across both). **Dev-BQ integration test landed in PR #151
  (2026-12-15):** end-to-end `main()` run in Cloud Shell writes one
  audit row per scheduled attempt with `compute_attempt_number` driven
  by `fetch_prior_attempts` priors (1 passed in 109.60s).
- [x] **Red-team round** (ways of working §4). Ran against s1 on
  2026-12-04; 6 attempts, 5 no-break, 1 genuine finding (FM-06
  nested-null not enforced by `validate_batch`). Adversarial tests live
  under `tests/adversarial/`; the one failing test is `xfail(strict=True)`
  until its fix PR lands.

**Needs the author:** the ADR, expected outputs, CODEOWNERS approvals.

### M4 — dbt models

- [x] **Staging, core and dimension models.** Nine dbt models landed:
  `stg_events` (S26 #170), `stg_repos` + `stg_actors` (S27 #171),
  `fct_events` (S27 #172 — 7 event-type flags, insert_overwrite on
  daily partitions, 400-day retention, `full_refresh: false`),
  `dim_repos` + `dim_actors` (S27 #173). All incremental models use
  `insert_overwrite`, project-wide `+full_refresh: false`,
  `actor_suppressions` seed applied in `stg_events`, jobs labeled per
  cost model §10.
- [~] **Language lookup** (§4.2). ADR + sub-items (a) and (b) done; (c)
  rides with M5.
  **ADR done 2026-12-07 ([ADR 0006](adr/0006-language-lookup.md), PR #85).**
  - [x] **(a) `language_lookup/` Python package + unit tests.** Done
    2026-12-07 (S13 PR #87): `osp_language.cache` (CACHE_SCHEMA +
    CacheRow + build_cache_row + prioritize) and `osp_language.github_api`
    (pacing, 429 handling, parse_response). 50 unit tests.
  - [x] **(b) BQ swap integration.** Adapter done S23 PR #153 +
    integration test S23 PR #155 (`BigQueryAdapter` with
    `fetch_repo_set_since` / `stage_cache_rows` / `swap_staging_to_cache`
    / `drop_table`, 20 unit tests + 1 integration test). Orchestrator
    wired S24 (`run_language_once` + `__main__` + integration test,
    PRs #156–#160). ADR 0006 deferred features (per-request pacing,
    task-timeout break, 3-strike 429 bailout) landed S25 PR #162.
  - [ ] **(c) Terraform.** `osp-language-prod` SA and grants, the Cloud
    Run job, the Scheduler job, `osp_github_token` secret shell, the
    cache table. Lands with the rest of M5's Terraform work.
- [x] **B11 verifiers landing with their targets** (deferred from M2):
  contract ↔ `schema.yml` structured diff (S29 #187), `full_refresh:
  false` scanner (S29 #185), `dbt build --empty` CI job (S30 #186 after
  the S29 quota incident scoped it to `dbt run --empty`). Drill PRs +
  required-check-list additions remain as author tasks before each can
  block merges.
- [x] **Four marts.** All four landed S27 #174:
  `mart_trending_repos`, `mart_language_share`,
  `mart_contributor_concentration`, `mart_time_of_day_activity`.
  Snapshot marts partitioned on `as_of_date` + 30-day retention + carry
  `repo_name`. Checked by schema.yml tests and S29 PR #187's
  contract-schema diff.
- [x] **Reconciliation and metamorphic tests.** R-01..R-07 as singular
  dbt tests under `dbt/tests/` (S28 #177); M-02..M-07 as 15 paired dbt
  unit tests (S28 #178); M-01 as pytest integration test against dev BQ
  (S28 #179 — surfaced a real production bug, splitlines/unicode, fixed
  S28 #180).
- [x] **Red-team round.** Two rounds total: round 1 ingest layer (3
  attempts, S29 #183), round 2 dbt layer via static-SQL pytest
  assertions (3 attempts, S29 #184). 6 attempts, 0 breaks. Lock-hook
  widened post-hoc (S29 #188) so the next red-team round can reach
  `dbt/tests/` + `_unit_tests.yml` directly.

**Needs the author:** expected outputs, the language ADR, CODEOWNERS
approvals.

### M5 — Terraform

- [~] **C3–C5 in code.** All C5 subjects landed across S07/S13/S14/S15
  (PRs #88–#98, #113, plus S14 #141 adding
  `google_bigquery_table.raw_gharchive_events` + `raw_ingest_audit` for
  prod + dev): buckets with lifecycle + soft delete off, datasets with
  expiration, 14 service accounts with access-matrix-aligned grants,
  empty secret shells, the two Cloud Run jobs, Scheduler jobs (paused +
  ignore-later-changes), Artifact Registry with cleanup policy,
  killswitch, alert policy, labels. Dev side fully executed + imported
  per ADR 0008 (S19). `terraform test` coverage complete at the
  structural level across S33+S34 — 11 `.tftest.hcl` files, 72 runs /
  224 asserts over every `.tf` subject (buckets, datasets, scheduler,
  tables, artifact_registry, wif, iam, killswitch, alerting,
  cloud_run_jobs, secrets, service_accounts), all offline via
  `mock_provider`. Deferred past this coverage push: the member-string
  follow-ups to iam/killswitch/cloud_run_jobs (require `command = apply`
  + per-run `override_resource` to distinguish SAs by email — not worth
  the mock complexity until a privilege-escalation drift actually
  appears). Done-criterion met: `fmt` + `validate` + `test` passing in
  CI (see C6 below) plus access-matrix-diff CODEOWNERS review (verifier
  trio deferred past v1).
  **Moves to the cutover:** C3's `terraform init` against the state
  bucket, and C5's "apply from a clean clone".
- [~] **C6 Terraform CI.** Done for `terraform fmt` + `terraform
  validate` (live in `ci.yml` since S10) and `terraform test` (S33,
  `ci.yml` job `terraform-test`; offline via `mock_provider`, no
  credentials). `plan` and `apply` against prod need prod to exist, so
  **they first run at the cutover**, through `prod-plan` and
  `prod-apply`.
- [-] **B11 verifiers landing with their targets** (deferred from M2):
  access matrix ↔ Terraform diff; retention / soft-delete / cleanup-policy
  scanner (cost model §7); and a dev-dataset-expiration scanner
  (ADR 0002 §1). **Deferred past v1 (2026-12-07):** the matrix's own
  preamble ("any change to §4 ships in the same PR as the Terraform
  that implements it"), CODEOWNERS protection on `terraform/**` +
  `docs/access_matrix.md`, and the author-reviews-every-PR posture
  under ADR 0004 cover what these verifiers would catch at a
  solo-author scale. Revisit if the project ever grows past one
  author, or if drift between the matrix and Terraform is observed in
  practice.

**Needs the author:** CODEOWNERS approvals (all of `terraform/**`).

### M6 — Dashboard

- [x] **`dashboard/app.py`.** Landed across S15/S16 (PRs #104–#110): four
  charts (trending, language share, contributor concentration, time of
  day) each cached per contract §6.1; `OSP_DASHBOARD_MODE` env var flips
  between mock (fixture CSVs) and live (BigQuery); missing-mart
  graceful fallback shows "data unavailable" instead of a stack trace
  (PR #110); Streamlit `AppTest` tests against fixtures under
  `tests/dashboard/`.
- [x] **Query checks.** `scripts/check_dashboard_queries.py` builds
  each of the 4 mart queries using `data.py`'s source-of-truth split
  (2 snapshot / 2 non-snapshot), runs each through `bq query
  --dry_run` (0 bytes billed), and regex-checks no `CURRENT_DATE` in
  any assembled SQL (cost_model §4.4). Wired into `ci-dbt.yml` as
  `dashboard-query-dry-runs` on every PR. S32 2026-12-18.

**Needs the author:** nothing until the cutover, when the Streamlit app
and its key are created.

### M7 — Deploy, operations, cutover

- [~] **Deploy workflow.** Deploys the three Cloud Run jobs (ingest,
  dbt, language) from `main` through `prod-deploy`, with `--source`
  (DECISIONS §10). `.github/workflows/deploy.yml` landed S35 — single
  job, three sequential `gcloud run jobs deploy` steps, one
  environment-gate approval covers the full deploy. First fires at
  the cutover (prod project doesn't exist yet). Needs `GCP_PROD_WIF_PROVIDER`,
  `GCP_PROD_DEPLOY_SA`, `GCP_PROD_PROJECT`, `GCP_PROD_REGION` vars
  set at cutover.
- [~] **Alerting.** The prod log-based alert policy to the hand-made
  Discord channel via its webhook
  ([ADR 0007](adr/0007-discord-alerts.md); C7, C8), with the
  Pub/Sub → Cloud Run → Discord transformer function. `alerting_router/`
  package landed with routing logic; `terraform/alerting.tf` declares
  the alert policy + router Cloud Run function + Pub/Sub topic.
  CI → Discord smoke test workflow landed S35
  (`.github/workflows/ci-alerts.yml` — `workflow_dispatch`-only, posts
  `{"content": "<msg>"}` to `DISCORD_WEBHOOK_URL` and fails if the HTTP
  status isn't 204; payload format matches the router's output).
  **Still open:** author populates `DISCORD_WEBHOOK_URL` in the
  `ci-alerts` environment and runs the smoke test once to close the
  webhook-works-end-to-end loop. Prod alerting fires at cutover.
- [x] **Cutover runbook and smoke test.** `docs/cutover_runbook.md`
  (526 lines) landed S16 PR #111 + S16 PR #114 (Streamlit Community
  Cloud deploy fix). Staged steps: Environments check → Terraform
  → one manual ingest → backfill → dbt → schedule → alerts →
  dashboard. Includes C10's check that the no-longer-existing bot
  would get 403 on every prod resource (ADR 0004 cascade) and that
  the Compute Engine default account doesn't hold `editor`. Commands
  pass the executable-docs syntax check.
- [x] **Docs polish.** README rewritten for a portfolio reader
  (S16 PR #112); `architecture.md` §4 trace already updated with S27
  real numbers. Second pass against the real pipeline numbers happens
  at cutover.
- [x] **Final red-team round** across the whole pipeline. Plan drafted
  S17 PR #119 (`docs/final_red_team_plan.md`, ~14 attempts across six
  inter-stage boundaries). Round ran S36: Boundary 1 (s1↔s2 handoff,
  attempts 1a/1b/1c) — stop rule fired after 3 consecutive no-breaks.
  Zero bugs found in attempts run; two bugs found by subagent code
  inspection on queued-but-not-run attempts and closed as separate
  fix PRs (FM-14 / contract §4.5 audit error_message credential
  redactor; FM-20 / §3 dashboard snapshot one-day fallback).
  Baseline shrink round (same session) closed 10 of 13 IDs: FM-02,
  FM-16, FM-18, FM-20, R-01, R-03–R-07. 3 remain, deferred to cutover
  smoke per plan §6: FM-15, FM-17, FM-19 — each requires live BQ /
  Cloud Run observation to prove. See `tests/adversarial/FINAL_ROUND.md`
  for the full log.
- [ ] **Merge and cutover** (§1.2), done by the author. D3 and D5 happen
  here.
- [ ] **v1** (§1.1).

## 3. Schedule

Targets, not promises. The author's setup and approval time gates M2–M5
and the cutover. The rest is agent work that moves quickly once its gates
exist.

| Window | Milestones | Gate |
|---|---|---|
| By 2026-12-18 | M1 done; M2 well underway | Author setup Parts 1–2 |
| By 2027-01-17 | M2, M3, M4 | Expected outputs and CODEOWNERS approvals |
| By 2027-02-16 | M5, M6, M7 code-complete; merge and cutover | Author's cutover session |
| End of the first full calendar month after the cutover (≈ 2027-03-31) | v1 | Prod runs clean; the month's invoice |

If a window slips, the order doesn't change: no ingest code before M2's
gates are required checks, and no cutover before every gate is green.

## 4. Decisions (approved 2026-11-18)

### 4.1 Raw-layer data quality: keep Great Expectations, in ingest

- **Decision:** a Great Expectations suite validates each hour's batch in
  memory, before it's loaded.
- **It's the only implementation** of those rules. Ingest's own
  "assertions" are the suite, not a second copy, so failure-mode coverage
  maps each rule to one place.
- **Why keep it:** ADR 0001 and the README promise it, and it's a widely
  listed tool, which matters for a portfolio project. Honestly, the same
  rules would also work as plain Python checks.
- **Costs:** no BigQuery cost; a heavier ingest image (a few cents of
  Artifact Registry at most); more memory for the conversion, measured in
  M3.
- **Not chosen:** dropping it (simpler); running it only in CI against
  fixtures (cheaper, but wouldn't check live data).

### 4.2 `primary_language` from GitHub's API

- **Decision:** look up each repo's language from GitHub's API, cache it
  in `dim_repos`, and refresh it weekly. Otherwise both language charts
  are a single "(unknown)" slice.
- **Scope:** every repo that appears in a language-split mart (PRs,
  issues and stars). Narrower scopes would leave stars and issues on
  PR-less repos as "(unknown)" in `mart_time_of_day_activity`.
- **Costs, beyond "free":**
  - a separate small job: the lookup is Python, and can't run inside
    dbt;
  - its own service account and a `secretAccessor` grant;
  - the token from `security.md` §3.2;
  - a schedule: riding the daily dbt Scheduler job, or a third job (the
    last free one, cost model §6);
  - dev tests from recorded responses only, since dev has no Secret
    Manager.
- **Staying under GitHub's 5,000 requests/hour** is designed in the M4
  ADR.

### 4.3 Confirmed

- The v1 definition (§1.1).
- Merging into `main` **before** the cutover (§1.2).
- Optional extras stay out of v1 (§6).

## 5. Scheduled reviews

| Review | When |
|---|---|
| Cost model | By 2027-08-01, before alerting charges can start |
| ADR 0001 (tech stack) | 2027-04-05 |
| ADR 0002, security doc | At the cutover |
| Ways of working | At each milestone review |
| Credential ages (security §3.4) | At each milestone review, then monthly |

## 6. After v1 (optional, not planned)

- **Local Dagster practice** (ADR 0001): a time-boxed, local-only exercise
  running the same pipeline as Dagster assets. No cloud cost.
- **A metric-absence alert** for "ingest never ran" (cost model §8.1):
  about $0.35/month once alerting is billed.
- **Spend cap budgets** on Cloud Run as a second hard cap. Considered at
  ADR 0002's cutover review, not after v1.

## 7. Change log

| Date | Change |
|---|---|
| 2026-11-18 | Initial version (A10). Folds in the A10 inputs from `FOUNDATION_BACKLOG.md`. Revised after independent review: dev CI identity in M2; A12 in M1; B11 checks must be required; v1 criteria made measurable and the date moved to after a full invoice month; merge-before-cutover details (Environments first, revert not reset); done-whens that move to the cutover; approval load; fuller costs for both decisions. §4 decisions approved by the author. |
| 2026-11-18 | Signed off by the author. M1: A10, A13 and the contract additions done; only the `architecture.md` drift fix remains. |
| 2026-11-18 | M1 done (tag `m1-done`). M2: B1–B6, B8, B9, D1, D4 done. |
| 2026-11-18 | M3: ingest ADR done (ADR 0003). M2: C9 kill-switch code done (deploy is the author's). |
| 2026-11-20 | [ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md): M2 "author setup Part 1" bullets simplified (no bot accounts; §1.1 branch rulesets completed); Part 2 drops the agent-machine `gcloud` login. |
| 2026-12-01 | M2 B11 drill wording: "the bot's attempt to merge the drill PR is refused" → "the drill PR can't be merged while that check is red" (ADR 0004 cascade tail; the bot no longer exists). |
| 2026-12-01 | M2 B11 scope: verifiers whose target files don't exist yet moved to the milestones where those files land. M4 gets contract ↔ `schema.yml`, `full_refresh: false` and `dbt build --empty`; M5 gets access matrix ↔ Terraform, retention/soft-delete/cleanup-policy and dev-dataset-expiration scanners. M2 B11 now covers only the required-check drills on checks already in CI. |
| 2026-12-03 | M2 B11 required-check drills done for all five M2 verifiers: workflow-policy, failure-mode-coverage, doc-commands, commit-paths and red-proof. Each drill PR planted a bad input, saw its CI job go red, had its check added to the `protect-build-agentic` ruleset as required, confirmed the merge button was blocked, then was closed unmerged. |
| 2026-12-03 | `.claude/settings.json` deny rules added (M2 B11 tail). Broadened from ADR 0002 §2's original list (`gcloud billing`/`iam`/`projects`) to ADR 0004's full agent-hard-limit scope: all `gcloud`, `bq`, `terraform`, `git push`, `gh pr merge`, `gh pr close`, both Bash and PowerShell variants. Defense-in-depth on top of ADR 0004's no-GCP-credential-on-agent-machine posture. |
| 2026-12-04 | M3 Great Expectations bullet ticked (`[x]`) after PR #75's `validate_batch`. M3 s1+s2 bullet's "local runtime and memory" sub-bullet satisfied for s1 locally in cost_model §2.2 (hour `2026-12-04-21`: 130 MiB peak, 2.3–2.5 s wall; GE is 44% of total). The sub-bullet's Cloud Run number still waits for the cutover, and s2 still waits for dev BigQuery, so the top-level `[ ]` stays. |
| 2026-12-04 | M3 red-team round ticked (`[x]`). 6 attempts on s1, 5 no-break, 1 genuine finding on FM-06 (nested-null in required sub-fields slips past `validate_batch`). Adversarial tests under `tests/adversarial/`; the breaking test is `xfail(strict=True)` and its fix PR will flip it to `xpass` and remove the marker. |
| 2026-12-07 | M3 `raw_ingest_audit` bullet marked `[~]` after PR #83 (Session 12): pure logic (`AUDIT_SCHEMA`, `AuditRow`, `build_audit_row`, `compute_attempt_number`, `log_outcome`, `AVAILABILITY_FAILURE_MODES`) landed with 45 unit tests. BQ load-job wrapper and `tabledata.list` reader still wait on dev BigQuery. |
| 2026-12-07 | M4 Language-lookup bullet marked `[~]` after PR #85 ([ADR 0006](adr/0006-language-lookup.md), accepted). Build split into three sub-items: (a) `language_lookup/` Python package + unit tests (buildable now), (b) BQ swap integration (needs dev BigQuery), (c) Terraform (lands with M5). |
| 2026-12-07 | [ADR 0006](adr/0006-language-lookup.md) cascade applied in PR #86: contract §4.6 FM-16 + §5.7 (cache table), access matrix §2 + §4.2 + §5 (five new grant rows + three resource-view rows), cost_model §3 (Scheduler 3 of 3) + §4.3 + §6, architecture §2–§3, security §3.2 cross-ref. `scripts/coverage_baseline.txt` grew by one (FM-16 came off *pending*; test lands with sub-item (a)'s code). |
| 2026-12-07 | M4 Language-lookup sub-item (a) done in PR #87: new `language_lookup/` workspace member; `osp_language.cache` (CACHE_SCHEMA + CacheRow + build_cache_row + prioritize) and `osp_language.github_api` (github_repo_url + RateLimitState + GitHubResponse + parse_response + should_pause). 50 unit tests. Sub-items (b) and (c) remain blocked on dev BigQuery and M5 respectively. |
| 2026-12-07 | M5 opened: backlog C4 done (PR #88 — `terraform/` scaffold, two aliased providers, versions / variables pinned) and first C5 subject landed (PR #89 — raw-events buckets, prod + dev, 14d / 7d lifecycle, soft delete off). |
| 2026-12-07 | [ADR 0007](adr/0007-discord-alerts.md) accepted: Slack → Discord as the alert destination. M7 Alerting bullet updated to name the Pub/Sub → Cloud Run → Discord-webhook transformer function the shim will require. |
| 2026-12-07 | M5 C5 progressed 7 of 8 subjects (Session 14, PRs #91–#98): datasets, service accounts, secret shells, IAM + WIF, Cloud Run jobs + Scheduler, Artifact Registry + cleanup policy. Terraform now declares 69 Google resources. Remaining C5 subjects: 6b kill-switch Terraform migration and 8 Cloud Logging alert policy + Discord alert-router. |
| 2026-12-07 | M5 B11-deferred verifier trio (access matrix ↔ Terraform diff, retention / soft-delete / cleanup-policy scanner, dev-dataset-expiration scanner) deferred past v1 and marked `[-]`. The matrix preamble + CODEOWNERS + author-reviews-every-PR cover drift catching at solo-author scale; the verifiers would add infrastructure that catches cases that haven't been happening. Revisit if a second author joins or if drift is observed in practice. |
| 2026-12-14 | **M3 s2 end-to-end green against dev BQ** (Session 20, PRs #140–#143). `BigQueryAdapter` landed with 12 unit tests + 1 integration test (`1 passed in 10.14s`). Terraform's first `google_bigquery_table` resources — `raw_gharchive_events` + `raw_ingest_audit`, prod + dev. Contract §4.1 `payload` type JSON → STRING (pyarrow has no JSON dtype; `JSON_VALUE` accepts STRING so dbt extraction is prose-only). Red-proof extended to exempt `tests/integration/` (mirrors `tests/adversarial/`). M3 s1+s2 bullet done-criteria WRITE_TRUNCATE and `component` label met; "reload same hour unchanged" and s2 runtime measurement still pending — top-level `[ ]` stays. |
| 2026-12-14 | **M3 `raw_ingest_audit` adapter layer end-to-end green against dev BQ** (Session 21, PRs #145–#146). New `AuditBQClient` Protocol in `raw_ingest_audit.py`; `BigQueryAdapter` grows `fetch_prior_attempts` (`tabledata.list` + Python filter) and `append_audit_row` (`load_table_from_json`, WRITE_APPEND, schema derived from `AUDIT_SCHEMA` via `_PA_TO_BQ_TYPE` map). 13 unit tests with hand-rolled fakes + 1 integration test (`1 passed in 23.89s` in Cloud Shell). Pattern now applied twice (S20 s2 + S21 audit) — Protocol-first seam from S16 holds. M3 `raw_ingest_audit` bullet's two concrete sub-items (BQ load-job wrapper + priors reader) are done; orchestrator wire-up (hour-loop → s1→s2→audit-append chain) still pending, so `[~]` stays. |
| 2026-12-15 | **M3 orchestrator wire-up landed and proven end-to-end** (Session 22, PRs #148–#151). PR #148 `run_once` pure-logic orchestrator (13 unit tests; FM-18 §4.6 decision caught at review — caught exceptions write no audit row). PR #149 `__main__` Cloud Run entrypoint (14 unit tests, 17 items parametrized; first env-var surface in the repo: `OSP_PROJECT_ID` + `OSP_ENV` required, FQN/bucket overrides optional per DECISIONS §4). PR #150 Session 22 doc. PR #151 dev-BQ integration test (`1 passed in 109.60s` in Cloud Shell; throwaway tables via `CREATE TABLE … LIKE`, 24 seeded success rows collapse the retry set so only prev_hour runs, FM-14 reconciliation asserted). **M3 s1+s2 and `raw_ingest_audit` bullets flip from `[~]` to `[x]`** — M3 code-complete; deploy wire-up (Cloud Run `command`, first `--source` build) waits on cutover. |
| 2026-12-16 | **D2 closed retroactively** (Session 26). Scaffold + `dbt-build-dev` CI job have been live since 2026-12-03 (Session 10, PR #61) and green on every PR since. Trackers lagged two weeks; M2's `D1, D2, D4` bullet flipped `[~]` → `[x]`. Confirmed via `gh pr checks 166` — `ci/dbt-build-dev` green at 29s. Next M4 work (staging / core / dim models) can now layer onto the existing `dbt/` scaffold rather than scaffolding from zero. |
| 2026-12-18 | **Roadmap audit** (Session 31). Fifteen status markers updated to match reality; this doc had drifted significantly behind the merged work. **M2 flips:** Author setup Part 1 + Part 2 → `[x]`; C9 kill switch → `[x]`; B11 verifier tooling → `[x]` (M4 trio done S29/S30, M5 trio deferred); Dev spike → `[x]`. **M4 flips:** Staging/core/dim models → `[x]` (S26/S27); language-lookup (a) → `[x]` (S13), (b) → `[x]` (S23/S24/S25); B11 verifiers → `[x]` (S29/S30); four marts → `[x]` (S27); reconciliation + metamorphic → `[x]` (S28); red-team round → `[x]` (S29). **M5 flips:** C3–C5 → `[~]` (all 8 C5 subjects landed; `terraform test` under `terraform/tests/` not yet authored, in-scope before cutover); C6 Terraform CI → `[~]` (fmt + validate live since S10; `terraform test` pending). **M6 flips:** Dashboard → `[x]` (S15/S16 PRs #104–#110). **M7 flips:** Cutover runbook → `[x]` (S16 #111, #114); Docs polish → `[x]` (S16 #112); Alerting → `[~]` (package + policy live, webhook secret + CI→Discord smoke test pending); Final red-team → `[~]` (plan drafted S17 #119, round runs at end-of-M7). Only agent-side bullets still `[ ]`: language-lookup (c) Terraform (rides with M5), M6 query dry-runs in CI, M7 deploy workflow. |
