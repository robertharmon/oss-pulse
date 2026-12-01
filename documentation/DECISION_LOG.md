# Decision Log

> **9 sessions**, most recent 2026-12-01. A session-indexed history of
> the project organized by subsystem. Each entry summarizes the
> motivating question and the outcome — read the linked session doc for
> full detail.

## Chronological Index

| Session | Date | Title | Subsystem |
|---|---|---|---|
| 01 | 2026-10-05 | [Initial Bootstrap and Foundation Documents](Session01_20261005_initial_bootstrap_and_foundation_docs.md) | Foundation & Governance |
| 02 | 2026-10-05 | [A5 Architecture Doc and Session-01 Docs Rescue](Session02_20261005_a5_architecture_doc.md) | Foundation & Governance |
| 03 | 2026-10-06 | [A6 CONVENTIONS.md and the No-Local-Docker Decision](Session03_20261006_a6_conventions_and_no_local_docker.md) | Foundation & Governance |
| 04 | 2026-11-11 | [Agentic Build-Out Setup, A7–A9, and the GH Archive URL Fix](Session04_20261111_agentic_build_out_setup.md) | Foundation & Governance / Infrastructure & Cloud |
| 05 | 2026-11-18 | [Phase A Close-Out: Cost Model, Security, Ways of Working, Roadmap, Contract IDs](Session05_20261118_phase_a_close_out_cost_security_roadmap.md) | Foundation & Governance / Infrastructure & Cloud / Analytics & Modeling |
| 06 | 2026-11-18 | [M1 Close, M2 Tooling and Verifiers, Kill Switch, ADR 0003](Session06_20261118_m1_close_m2_tooling_killswitch_adr0003.md) | Foundation & Governance / Infrastructure & Cloud / Data Ingestion / Orchestration & Observability |
| 07 | 2026-11-20 | [Author Setup Walkthrough and ELI5 of the Gated Items](Session07_20261120_author_setup_walkthrough.md) | Foundation & Governance / Infrastructure & Cloud |
| 08 | 2026-11-30 | [ADR 0004 Cascade, Lock-Hook Live Check, and Author Setup §1.4 Close](Session08_20261130_adr0004_cascade_part1_close.md) | Foundation & Governance / Infrastructure & Cloud |
| 09 | 2026-12-01 | [Author Setup Part 2 and ADR 0005 (Personal Google Account)](Session09_20261201_part_2_dev_project_adr0005.md) | Foundation & Governance / Infrastructure & Cloud |

---

## Subsystem: Foundation & Governance

Repo setup, documents, workflow conventions, decisions, backlog,
CLAUDE.md, ADRs, session docs.

- **S01** — How does a brand-new repo begin as a serious portfolio
  project without accruing scaffolding debt?
  Landed the full set of foundation documents (README, DECISIONS,
  FOUNDATION_BACKLOG, OPEN_LOOPS, CLAUDE.md) and the first ADR (tech
  stack rationale). Established the PR-only workflow via a
  `protect-main` GitHub ruleset, which required one configuration
  iteration (empty target-branches list caught by smoke test, fixed,
  re-verified with both direct push and force push rejected). Instituted
  the no-AI-attribution rule in three places (global CLAUDE.md, project
  memory, DECISIONS §9) and adopted the session-doc / decision-log
  methodology at session end. Backlog: 6/14 Phase A + 2/10 Phase B
  complete.
- **S02** — How do the pieces committed to in ADR 0001
  actually fit together end-to-end, and how do we get `main` back in
  sync with Session 01's narrative?
  Rescued Session 01's methodology-adoption commit, which had been
  pushed to a branch but never opened as a PR, by cherry-picking it
  onto a fresh branch and merging as PR #6 — this is what put
  `documentation/Session01…md` and `documentation/DECISION_LOG.md` on
  `main` for the first time. Then landed `docs/architecture.md` as PR
  #7, closing A5: an ASCII diagram, per-component responsibility
  table, end-to-end trace of one `WatchEvent` from GH Archive to a
  Streamlit chart, failure-boundary matrix, and security-boundary
  summary — satisfying the "trace one record without reading another
  file" done criterion. Backlog: 7/14 Phase A complete.
- **S03** `current` — How do we lock the project's style conventions
  in one file without re-litigating what DECISIONS.md already locks,
  and does oss-pulse want the same Docker-everywhere local
  environment that color-analytics uses?
  Closed A6 by landing `CONVENTIONS.md` (PR #9) — a pointer-heavy
  consolidation that references DECISIONS.md §4/§6/§7/§8/§9 for
  anything already locked and adds the ground DECISIONS.md doesn't
  cover: Python style (ruff, mypy strict), SQL style (sqlfluff,
  lowercase keywords, leading commas, CTEs over subqueries, no
  `SELECT *` in prod models), PR title shape, and the comments rule
  (default none; comments only when the *why* is non-obvious). The
  comments rule is deliberately placed in CONVENTIONS.md rather than
  DECISIONS.md — style conventions and operating decisions have
  different half-lives and audiences. Separately, in the same PR,
  locked DECISIONS §10 — no local Docker; deploy via `gcloud run
  deploy --source .` (Cloud Run Buildpacks); local dev tools and
  Python deps managed by `uv`. The decision is ~60% technical
  (Windows WSL2 overhead, pre-commit speed, IDE tool visibility, the
  pure-Python stack doesn't fight you to install) and ~40% honest
  portfolio-narrative hedging (the deployment artifact is still a
  container; Google writes the Dockerfile for free). Operationally,
  this session also brought `gh` CLI online (first terminal-opened
  PRs — #8, #9, #10) and surfaced that OAuth is the right credential
  for a human-on-laptop workflow, not fine-grained PATs. Backlog:
  8/14 Phase A complete.

- **S04** `current` — How can agents finish the build safely while the author has little time?
  Locked ADR 0002: agents work on a `build/agentic` integration branch
  (baseline tag `baseline-pre-agentic` on `main`), test-first with seven
  verifier types, using their own bot identities, against a billed dev
  project with hard caps (billing kill switch, query quota, table
  expiry). Independent review agents caught 5 blockers across 4 PRs
  before merge, including that the first-choice no-billing sandbox
  can't run dbt incremental models and that agents had been running
  with the author's credentials. Closed A7 (data contract), A8 (access
  matrix) and A9 (runbook); found that GH Archive URLs use an unpadded
  hour, which turned the contract's ~35% missing-hour rate into 72/72
  present. Backlog: 10/14 Phase A.

- **S05** `current` — What's left between the docs and a build agents can run against?
  Closed Phase A: A11 cost model, A12 security posture, A13 ways of
  working, A10 roadmap (seven milestones to v1, approved), plus stable
  contract IDs (FM-01…FM-20, R-01…R-07, M-01…M-07). The author chose one
  promotion of `build/agentic` into `main`, made at code-complete and
  before the cutover, because prod deploys only from `main`. Commits
  stay authored by Robert under the bot. Four independent reviews found
  14 blockers, mostly interactions between new and older decisions, all
  fixed before merge. Backlog: 14/14 Phase A.

- **S06** `current` — What can be built before the author's account setup, and how do agent roles get enforced?
  Closed M1 (architecture drift fix, tag `m1-done`) and built M2's
  cloud-free parts: a uv workspace, ruff/mypy/pytest, sqlfluff,
  SHA-pinned pre-commit with gitleaks, 12 CI jobs, CODEOWNERS without a
  `*` rule, each gate drilled with a planted bad input. B11 verifiers:
  failure-mode coverage with a shrink-only baseline, no-mixed-commits,
  executable docs, workflow policy, and a red-proof check that runs a
  PR's new tests against its stubs commit. After the author's "You are
  the builder agent", added a lock hook that keys on the hook input's
  `agent_id` to enforce agent roles, and moved all test-writing to a
  test-writer agent. Its audit of the builder-written verifier tests
  found 13 real gaps, all fixed in the scripts (195 tests).

- **S07** `design-only` — What exactly is the author on the hook for before agent work can resume?
  Discussion-only session: ground-up ELI5 of every author-gated item
  in `docs/author_setup.md` (GCP projects, billing caps vs. alerts,
  BigQuery quotas, bot identities, GitHub Environments, Pub/Sub
  trigger flow, Workload Identity Federation, required vs. advisory
  CI checks, deny-rule self-reference), followed by an interactive
  Part 1 walkthrough. The author completed §1.1 (both branch
  rulesets: `protect-main` tightened with Code Owners review +
  Repository admin bypass "For PRs only"; `protect-build-agentic`
  created targeting branch `build/agentic` by pattern, 0 approvals,
  force-pushes/deletions blocked, empty bypass list) and paused
  before §1.2. Quiz on the 14 ELI5 topics drafted to
  `documentation/quizzes/Quiz07_…md`, deferred to Session 08.

- **S08** `closed` — Can Part 1 of author setup close out before Part 2 begins?
  Landed PR #48 (the ADR 0004 doc cascade, 16 files, author merged
  into `build/agentic` as `8a699c3`) so every tracker and operating
  doc matches "no bots; author in the loop". Confirmed the lock hook
  denies the builder Write and Edit on test paths (both halves of the
  `lock-hook-live-check` memory closed; memory retired). Walked the
  author through `author_setup.md` §1.4 interactively: Private
  vulnerability reporting, Dependabot alerts, Secret Protection
  (secret scanning + push protection in one umbrella), Actions
  SHA-pinning with an explicit third-party allowlist
  (`astral-sh/setup-uv`, `hashicorp/setup-terraform`,
  `google-github-actions/auth`), and the `ci-alerts` environment
  scoped to `main` + `build/agentic`. Part 1 of author setup is now
  complete; Quiz 07 was explicitly declined.

- **S09** `closed` — Can Author Setup Part 2 land in one session, and how do we absorb drift the agent catches along the way?
  Three PRs plus the end-to-end Part 2 walkthrough. PR #50 fixed two
  pockets of ADR 0004 drift the agent caught during next-step
  planning (M2 B11 drill wording still named the bot; four verifier
  bullets targeted dbt/Terraform files that don't exist yet) — wording
  fixed and the four bullets moved to M4 and M5 where their targets
  land. PR #52 landed [ADR 0005](../docs/adr/0005-personal-google-account.md):
  Google's per-phone-number signup limit blocked creating a dedicated
  account mid-§2.1, so the author's existing Google account is used;
  DECISIONS §1 amended with a pointer blockquote and change-log row;
  every project-level safety mechanism (kill switch, quotas, dataset
  expiration, ADR 0004 no-`gcloud`-on-agent posture) preserved. PR #53
  cascaded four Session 09 findings into the operating docs: new
  Console "Enforcement" toggle on budgets (pick Alerts only); quota
  editor now TiB-only by default (type `0.01` TiB for 10.24 GiB);
  `iam.serviceAccountKeyExpiryHours` org policy unavailable on personal
  accounts (dashboard key's 90-day rotation is the only expiry guard
  for now); and `killswitch/deploy.sh` is missing a
  `serviceusage.serviceUsageConsumer` grant on the trigger SA (hand-applied,
  open-looped for a code fix). No ELI5 topics came up; no Quiz 09.

## Subsystem: Infrastructure & Cloud

Terraform, GCP resources, networking, IAM, Secret Manager, remote
state.

- **S04** `design-only` — Who and what may touch each GCP resource, and how is spend capped?
  Two billed projects (dev, prod) each with a billing kill switch,
  10 GB/day query quota and budget alerts; a canonical IAM bindings
  table (`docs/access_matrix.md`) built to be diffed against Terraform,
  with prod CI identities gated by author-approved GitHub Environments
  and WIF pinned to the repo's numeric ID. Rejected the BigQuery
  no-billing sandbox (no DML, 10 GiB lifetime storage, 60-day expiry).
- **S05** `design-only` — What does it cost, and what must the security posture cover?
  Measured volumes (87.7 MB/day gzipped, 92% payload) and verified live
  prices. Found that the 10 MB-per-query billing minimum counts against
  the daily quota, so the hourly dbt build was replaced by hourly ingest
  plus a daily build: ~2–4 GB/day instead of 35–56. Expected spend is
  $0.00–0.15/month. Security: credential inventory and rotation; the
  dashboard key as the one key file (DECISIONS §5 amended); CI's Slack
  webhook as an environment secret; a CI dev identity via WIF.
- **S06** `built, not deployed` — How does spend get a hard stop?
  The billing kill switch (C9): a Cloud Run function that unlinks billing
  when a budget notification shows spend over the cap, simulate mode by
  default, and a `deploy.sh` the author runs in Cloud Shell that applies
  exactly the access matrix's four grants and can publish a drill
  message. Tests by a test-writer agent (32), confirmed red by CI.

- **S07** `in progress` — Can the author start the dev project without reading the full setup doc?
  Delivered a sequenced playbook of `docs/author_setup.md` Parts 1–2
  with first-principles explanations of every concept the author
  hadn't encountered before. §1.1 completed (branch rulesets). Then
  [ADR 0004](../docs/adr/0004-no-bot-identities-author-in-the-loop.md)
  (2026-11-20) dropped the bot Google + GitHub accounts and the
  agent-machine `gcloud` login, collapsing Part 1 to §1.4
  (repo-security settings + `ci-alerts` environment) and Part 2 to
  §§2.1–2.3 + §2.5 (dev project, budget, Pub/Sub, quota,
  `osp-builder-dev` SA and bucket, kill-switch deploy + drill, CI
  WIF). All remaining author work carries over to Session 08+.

- **S08** `author setup Part 1 done` — Which §1.4 controls does GitHub actually surface now, and is CI compatible with them?
  Enabled Private vulnerability reporting, Dependabot alerts, and
  Secret Protection (GitHub's current umbrella for secret scanning +
  push protection). Chose Actions permissions option 2 (robertharmon
  + select non-robertharmon) + the "Allow actions created by GitHub"
  checkbox + an explicit third-party allowlist (three namespaces,
  each with `@*`) + require-SHA-pinning — this lets our existing
  SHA-pinned `actions/*`, `astral-sh/setup-uv`, `hashicorp/setup-terraform`
  jobs keep working and preemptively covers `google-github-actions/auth`
  for M3+. Created `ci-alerts` environment, no reviewers, deployment
  branches `main` and `build/agentic` (not a repo secret, because
  that would let any branch's workflow read `SLACK_WEBHOOK_URL`
  once it's added at C7).

- **S09** `author setup Part 2 done, M3 unblocked` — Does the dev
  cloud setup survive an end-to-end walkthrough, and what's bruising
  in the live Console that the docs don't mention?
  Executed Part 2 end-to-end: `oss-pulse-dev-2026` created with
  billing linked, $2 budget wired to Pub/Sub topic `osp-budget-dev`,
  BigQuery query quota at 10.24 GiB/day (`0.01` TiB — Google tightened
  the quota editor to a TiB-only granule and accepts a decimal),
  `osp-builder-dev` with `bigquery.dataEditor` + `bigquery.jobUser`,
  `osp-raw-events-dev` bucket with a 7-day lifecycle and `storage.objectUser`
  for the builder SA, kill switch deployed and drilled live
  (`kill switch: disabled` at 18:55:14 UTC, billing unlinked and
  re-linked), and `osp-ci-dev` with a WIF pool + provider trusted to
  `repository_id == '1406578436'` and `event_name != 'pull_request_target'`.
  WIF proven end-to-end via a throwaway PR #51 (`chore/wif-drill`) that
  ran `bq query SELECT 1` and went green, then was closed without
  merging. Four drift findings surfaced during execution — budget
  Enforcement toggle, quota TiB granule, org-policy unavailability on
  personal accounts, and `deploy.sh`'s missing
  `serviceusage.serviceUsageConsumer` grant — were cascaded into
  `OPEN_LOOPS.md`, `docs/author_setup.md` and `docs/security.md`
  through PR #53.

## Subsystem: Data Ingestion

Fetchers, raw landing, Parquet schema, retries, backfill.

- **S06** `design-only` — How do ingest and the build run, and how is history backfilled?
  ADR 0003: Cloud Run jobs for both (ingest at `:15`, dbt at 01:30 UTC),
  no platform retries. The first backfill design (widen expiration, then
  restore) failed review on quotas, data-loss risk and one bad hour
  blocking every build. Final: a raw backfill twin without expiration,
  `stg_events` as a view, at most 4 eligible catch-up days per build, a
  day eligible only once all its hours have ended, and ingest refusing
  any load that would expire on arrival. 35 days at the cutover.

## Subsystem: Analytics & Modeling

dbt staging / intermediate / marts, data quality tests, lineage, grain
decisions.

- **S05** `design-only` — What exactly will the tests hold the pipeline to?
  Retention per table (raw and staging 3 days, facts 400, snapshot marts
  30), `insert_overwrite` incrementals, NOT NULL as schema constraints,
  and a daily build that catches up late or failed days from
  `raw_ingest_audit`. Twenty failure modes with a retry/alert rule
  (availability vs content), seven balancing counts and seven
  metamorphic relations, each with a stable ID for the coverage check.

## Subsystem: Orchestration & Observability

Scheduling, retries, alerting, dashboards, consumer layer.

- **S06** `design-only` — What triggers what?
  Two Scheduler jobs call Cloud Run jobs' `:run` API with `run.invoker`
  (runs, can't pass overrides); replays and backfills are author-started
  executions. Scheduler timeouts became moot; the build's window is
  capped so every build fits the 6 GiB per-identity quota.

---

## Current Outlook

**Where we are:** M1 is done (`m1-done`). **Author Setup Part 2 is now
closed** after **S09**: dev GCP project `oss-pulse-dev-2026` live with
billing linked, $2 budget wired to Pub/Sub, 10.24 GiB/day BigQuery
quota, `osp-builder-dev` and `osp-ci-dev` SAs, `osp-raw-events-dev`
bucket, kill switch deployed and live-drilled, WIF-authenticated CI
proven end-to-end. [ADR 0005](../docs/adr/0005-personal-google-account.md)
records the decision to use the author's existing Google account after
Google's phone-number signup limit blocked a dedicated one.
- `main` is still at `baseline-pre-agentic`.
- `build/agentic` carries the three S09 PRs (#50 M2 B11 cascade tail,
  #52 ADR 0005, #53 findings cascade) on top of the ADR 0004 cascade,
  the toolchain, 12 CI jobs, the B11 verifiers, the agent definitions,
  the lock hook, the kill-switch code, and ADR 0003 applied across the
  docs.
- **Dev cloud resources exist** in `oss-pulse-dev-2026` (see S09 and the
  Infrastructure & Cloud subsystem entry for the full list). No prod
  resources yet.

**What's open:**
- **M3 ingest** is unblocked. `s1_gharchive_hour_to_gcs_parquet` and
  `s2_gharchive_gcs_parquet_to_bq_raw`, test-first, with
  `raw_ingest_audit` and Great Expectations in-ingest per ADR 0003 §1.
- **Required status checks in `protect-build-agentic`:** the existing CI
  verifiers (`red-proof`, `commit-paths`, `failure-mode-coverage`,
  `doc-commands`, `workflow-policy`, plus the seven B6 jobs) each need a
  drill PR and then to be wired as required status checks by the author.
  Likely a focused session.
- **`.claude/settings.json` deny rules** (ADR 0002 §2): agent drafts the
  JSON, author pastes.
- **`killswitch/deploy.sh` code fix:** add the
  `serviceusage.serviceUsageConsumer` grant so a cutover-day deploy
  doesn't repeat today's by-hand step (`OPEN_LOOPS.md`).
- **B11 remaining:** contract ↔ dbt diff and `full_refresh: false` scanner
  (M4); access matrix ↔ Terraform, retention/soft-delete/cleanup-policy
  scanner and dev-dataset-expiration scanner (M5). Moved out of M2 in S09.
- **`OPEN_LOOPS.md` CI status checks → `protect-main`:** author action.
- **Quiz 07** still declined; no Quiz 09 (no ELI5 topics in S09).

**What's next:** M3 ingest code (ADR 0003 shape), test-first. No further
cloud setup is gating.

**Review triggers:**
- **ADR 0001:** the 2027-04-05 checkpoint, or the earlier triggers in the
  ADR.
- **ADR 0002, ADR 0003 and the security doc:** at the cutover, or if the
  kill switch fires, or an agent PR weakens a check.
- **Cost model:** by 2027-08-01, before alerting charges can start.
