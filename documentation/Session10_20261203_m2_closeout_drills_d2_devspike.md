# Session 10 — M2 Close-Out: B11 Drills, D2 dbt Hello World, Dev Spike, Deny Rules

**Date:** 2026-12-03
**Status:** Complete. Twelve PRs: five B11 required-check drill PRs (#55–#59, closed unmerged by design), the drills-done tick (#60), D2 scaffolding (#61), dev-spike item 4 script and results (#62–#63), dev-spike item 2 script and partial results (#64–#65), and `.claude/settings.json` deny rules (#66). M2 is effectively closed — only M4/M5-deferred verifier work and real-data measurements (items 1, 3, 5 of the dev spike) remain, both correctly moved out of M2 by design. M3 ingest is the next thing to pick up.
**Focus:** Execute the five M2 B11 required-check drills, land D2 (dbt walking skeleton against dev BigQuery), close what's measurable in the cost-model §9 dev spike, and pin down the ADR 0002 §2 deny-rules tail.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [B11 Required-Check Drills (PRs #55–#60)](#3-b11-required-check-drills-prs-5560)
4. [D2 — dbt Walking Skeleton Against Dev (PR #61)](#4-d2--dbt-walking-skeleton-against-dev-pr-61)
5. [Dev Spike — Cost Model §9 (PRs #62–#65)](#5-dev-spike--cost-model-9-prs-6265)
6. [`.claude/settings.json` Deny Rules (PR #66)](#6-claudesettingsjson-deny-rules-pr-66)
7. [Deferred Items](#7-deferred-items)
8. [Files Changed](#8-files-changed)
9. [External State Changed (Not in Repo)](#9-external-state-changed-not-in-repo)

---

## 1. Overview

Six pieces of work, in order:

1. **PRs #55–#59 — Five B11 required-check drill PRs.** Each planted a known bad input so one verifier CI job would go red; the author then added that check as a required status check on the `protect-build-agentic` ruleset, confirmed the merge button was blocked, and closed the drill PR unmerged. Covered `workflow-policy`, `failure-mode-coverage`, `doc-commands`, `commit-paths`, and `red-proof`. The `commit-paths` and `red-proof` drills used the test-writer subagent for test-path writes, since the lock hook correctly refuses those to the builder.
2. **PR #60 — Drills-done tick.** `docs/roadmap.md` M2 B11 and `FOUNDATION_BACKLOG.md` change log reflect the five drills complete. B11 stays `[~]` pending M4/M5-deferred verifiers (contract ↔ `schema.yml`, Terraform diffs, retention scanners).
3. **PR #61 — D2 dbt walking skeleton.** `dbt_project.yml`, `profiles.yml` (env-driven, `oauth` method so WIF populates ADC in CI), `dbt-core>=1.9` + `dbt-bigquery>=1.9` in the dev dep group, and a new `dbt-build-dev` CI job that authenticates via WIF (`GCP_DEV_WIF_PROVIDER` + `GCP_DEV_CI_SA` variables from Session 09) and builds `hello_world` (`select 1 as n`) against `osp_analytics_dev`. dbt auto-created the dataset on first run.
4. **PRs #62–#63 — Dev spike item 4 (Zstandard Parquet + REQUIRED).** Script + Cloud Shell run + cost_model.md §2.1 update. Both preconditions confirmed: BQ loads Zstandard Parquet; BQ rejects a NULL row against a `REQUIRED` destination column (`400 Required field n cannot be null`). Side finding recorded: the destination schema's `REQUIRED` mode is what gates the load, not the pyarrow field nullability.
5. **PRs #64–#65 — Dev spike item 2 (`dbt build --empty` billing, partial).** `bytes_billed = 0` on `hello_world`, but only because the model is scalar-only (`select 1 as n`, no `FROM`) — BigQuery has nothing to scan, so the 10 MB-per-query minimum doesn't apply. Full item 2 answer needs a model with real `ref()`/`source()`, deferred to M3. Useful side finding recorded: scalar-only models cost 0, not the 10 MB floor.
6. **PR #66 — `.claude/settings.json` deny rules.** ADR 0002 §2 had called for deny rules on `gcloud billing`/`iam`/`projects` and prod-project-ID commands. Broadened to ADR 0004's full agent-hard-limit scope: all `gcloud`, `bq`, `terraform`, `git push`, `gh pr merge`, `gh pr close`, both Bash and PowerShell variants. One-off: author granted a specific in-session permission for the agent to edit the normally-off-limits settings file.

No ELI5 topics came up during the session, so no quiz was created.

## 2. Motivation and Context

Session 09 closed Author Setup Part 2 and unblocked M3. But M2 itself still had a punch list:

- **B11 required-check drills.** The five verifiers in CI (`workflow-policy`, `failure-mode-coverage`, `doc-commands`, `commit-paths`, `red-proof`) were already being called by the CI workflow, but none of them were *required* status checks. A check that goes red but doesn't block the merge binds nothing (ways of working §3.3). Drills were the last mile.
- **D2 — hello-world dbt against dev BigQuery.** Walking-skeleton proof that dbt + WIF + dev project all speak to each other end-to-end. Unblocked by Session 09's CI identity.
- **Dev spike (cost_model §9).** Measurements to pin numbers in the cost model before M3 ingest is designed around assumed values.
- **ADR 0002 §2 deny rules.** Defense-in-depth for the agent's shell tools. Never added.

The session worked straight down that list.

## 3. B11 Required-Check Drills (PRs #55–#60)

### 3.1 The pattern, picked once

Each drill is three moves: the agent commits a bad input on a branch; the author pushes, opens the drill PR, watches CI go red, adds the failing check as a required status check in `protect-build-agentic`, confirms the merge button is now blocked, and closes the PR unmerged. The drill PR exists only to prove two things at once: the check detects the bad input, and the ruleset binds the check.

Chose five separate drill PRs instead of one bundled branch so each verifier's red state is visually isolated in CI, and so one drill's syntax error can't hide another's.

### 3.2 Drill results

| # | Check | Planted bad input | Expected error (local verify) |
|---|---|---|---|
| #55 | `workflow-policy` | New `.github/workflows/drill_b11_workflow_policy.yml` with `pull_request_target:` | `uses pull_request_target, which is banned` |
| #56 | `failure-mode-coverage` | Added `FM-99` to `scripts/coverage_baseline.txt` | `FM-99: on the baseline but not a live contract ID` |
| #57 | `doc-commands` | New `docs/drill_b11_doc_commands.md` with a ```` ```bash run ```` block containing `exit 1` | `::error ...drill_b11_doc_commands.md,line=8::run block failed` |
| #58 | `commit-paths` | One commit touching `tests/drill_..._test_side.md` + `ingest/drill_..._code_side.md` | `commit ... mixes test paths [...] with non-test paths [...]` |
| #59 | `red-proof` | `tests/test_drill_b11_red_proof.py` with `def test_...(): assert True` | `not red against the stubs (passed)` |

All five verified locally with `uv run python -m scripts.check_<verifier>` before push.

### 3.3 Lock-hook interaction on drills #58 and #59

The lock hook (`scripts/lock_paths_hook.py`) refused the builder's attempt to `Write` the test-path file on drill #58 (`tests/drill_b11_commit_paths_test_side.md`). That's correct — the policy is that only the test-writer subagent writes test paths (ways of working §3.1). Delegated to test-writer for both drill #58 (test-side marker) and drill #59 (the always-passing test). The builder then produced the single mixed commit on #58 by staging both the test-writer's and its own file together — the commit-paths check is the git-level backstop for exactly this scenario, and it caught the commit on CI.

Noted: on drill #5 (red-proof), the first file was named `drill_b11_red_proof.py` — not `test_...` — and `check_red_proof.py` filters to files whose basename starts with `test`. Fixed via `git mv` + `git commit --amend` (a rename via Bash, not a test-write via file tools, which keeps it within the lock hook's rules). Flagging because it's a subtle naming requirement that doesn't appear in CLAUDE.md or CONVENTIONS.md — worth remembering when writing adversarial tests later.

### 3.4 Drills-done tick (PR #60)

`docs/roadmap.md` M2 B11 bullet now says "required-check drills for all five M2 verifiers done 2026-12-03." The "Author actions" bullet moves from `[ ]` to `[~]` — done for the five M2 verifiers, pending for M4/M5-deferred ones. `FOUNDATION_BACKLOG.md` change log gets a matching row. B11 stays `[~]` overall.

## 4. D2 — dbt Walking Skeleton Against Dev (PR #61)

### 4.1 Three design calls, all defaults

Asked three via AskUserQuestion: (a) scope — one PR all the way vs. staged; (b) auth — WIF+oauth vs. key file; (c) target dataset — `osp_analytics_dev` vs. a throwaway `osp_sandbox_dev`. All three defaults accepted.

Rationale for the defaults:
- **One PR.** D2's "done when" is `dbt build` running in CI against dev. A staged scaffold-first PR would stop short of that.
- **WIF+oauth.** DECISIONS §5 bans key files. dbt-bigquery's `oauth` method reads Application Default Credentials, which `google-github-actions/auth@...` populates in CI. Zero key material anywhere.
- **`osp_analytics_dev`.** Matches DECISIONS §4 ("marts live in analytics"). dbt auto-creates on first build because `osp-builder-dev` and `osp-ci-dev` both have `bigquery.dataEditor` at project scope. M5 Terraform will own dataset creation in prod; dev stays dbt-managed.

### 4.2 Files

- `dbt/dbt_project.yml`: name `oss_pulse`, profile `oss_pulse`, standard folder layout, `hello_world` materialized as a table under `models.oss_pulse.hello`.
- `dbt/profiles.yml`: single `dev` target, `oauth` method, `project` and `dataset` from `env_var('DBT_PROJECT')` / `env_var('DBT_DATASET')`. Committed to the repo — satisfies DECISIONS §5 because env-var references are not secrets. Thread count 4, interactive priority, 300s job timeout, 1 retry.
- `pyproject.toml`: `dbt-core>=1.9,<1.10` and `dbt-bigquery>=1.9,<1.10` in the dev dep group with a short comment flagging that both move into their own workspace member when the dbt Cloud Run image gets built (M7). dbt 1.9 prints a deprecation warning — tracked implicitly by the version pin, revisit at M4.
- `.github/workflows/ci.yml`: new `dbt-build-dev` job, scoped `id-token: write` only on itself (not top-level, per security §6), authenticates via `google-github-actions/auth@7c6bc77...` (v3.0.0, SHA resolved from `gh api repos/.../git/refs/tags/v3.0.0`), sets `DBT_PROJECT=oss-pulse-dev-2026` and `DBT_DATASET=osp_analytics_dev`, runs `uv run dbt build --project-dir dbt --profiles-dir dbt --target dev`.
- `killswitch/requirements.txt`: regenerated from `uv.lock` (lock refresh for the new dbt deps caused transitive-dep hash churn; the `lint-python` job enforces the export stays in sync).

### 4.3 First CI run

Green on first push. dbt auto-created `osp_analytics_dev` and the `hello_world` table. Confirms the four preconditions worked end-to-end: WIF token exchange, ADC population for dbt-bigquery, dataset auto-create permission on `osp-ci-dev`, and the Zstandard-free walking skeleton.

## 5. Dev Spike — Cost Model §9 (PRs #62–#65)

### 5.1 Scope decision

Of the six §9 items, only two are tractable without real raw data or deployed infrastructure:

| Item | Status | Reason |
|---|---|---|
| 1 — Physical vs logical storage incl. time-travel | Defer to M3 | Needs a raw table with data aged ≥7 days |
| 2 — `dbt build --empty` billing | **Partial**, this session | Scalar-only hello_world shows a floor-cost edge case; representative measurement needs a real-FROM model |
| 3 — JSON column (`payload.action`) reads | Defer to M3 | Needs raw JSON payloads |
| 4 — Zstandard Parquet loads + REQUIRED vs nullable | **Done**, this session | Pure Python + BQ load jobs; no real data needed |
| 5 — `insert_overwrite` incremental models | Defer to M3 | Needs a dbt incremental against raw |
| 6 — Buildpack image sizes | Defer to M7 | Needs deployed Cloud Run images |

Did items 2 and 4 this session; the rest roll forward as design-stable not-yet-measurable inputs.

### 5.2 Item 4 (PRs #62–#63)

**Script (#62):** `scripts/dev_spike_parquet_load.py`. Writes two Parquet files via pyarrow, uploads to `gs://osp-raw-events-dev/dev-spike/<run>/`, loads each into a throwaway `osp_analytics_dev.dev_spike_...` table against a `REQUIRED` schema, prints job stats, deletes everything. Deps supplied ephemerally via `uv run --with google-cloud-bigquery --with google-cloud-storage --with pyarrow python ...` — the project doesn't need these in its committed deps until M3 ingest. pyproject.toml gets a mypy override for the script for the same reason.

Note: syntax gotcha — `uv run --with` takes one package per flag, not a space-separated list in a single flag. Robert hit `Expected one of ..., found 'g'` on the first run.

**Results (#63), in cost_model.md §2.1:**

| Precondition | Result |
|---|---|
| BQ loads Zstandard Parquet | **Yes.** 3-row test file (497 B) loaded; `job.output_rows = 3` |
| BQ rejects nulls into a REQUIRED column | **Yes.** `BadRequest: 400 Required field n cannot be null` |

**Design-level finding:** The destination schema's `REQUIRED` mode is what gates the load, not the pyarrow field nullability. So §8.3's design — write Parquet with whatever pyarrow produces, load into a REQUIRED schema per data contract §4.1 — is safe: any NULL that slips through fails the load loudly, never silently.

### 5.3 Item 2 (PRs #64–#65)

**Script (#64):** `scripts/dev_spike_dbt_empty_billing.py`. Shells out to `uv run dbt build --empty --target dev`, then parses `dbt/target/run_results.json` for `adapter_response.bytes_billed` per model (dbt-bigquery adapter populates it). No new deps; stdlib + subprocess only.

**Results (#65), partial:**
- `hello_world`: `bytes_billed = 0`, `bytes_processed = 0`.
- But `hello_world` is `select 1 as n` — scalar-only, no `FROM`. BQ has nothing to scan, so it charges 0 with or without `--empty`. The 10 MB-per-query minimum question is **not answered** by this measurement.
- A representative measurement needs a model with `ref()` or `source()` against a non-trivial table, which waits for M3.

**Useful side finding recorded:** in a `dbt build --empty` run, any scalar-only model costs 0 bytes, not the 10 MB floor. That lowers the floor-cost estimate for the planned pre-merge `dbt build --empty` CI job (part of B11's M4-deferred verifier set) proportionally to how many models stay scalar-only.

## 6. `.claude/settings.json` Deny Rules (PR #66)

### 6.1 Scope broadening

ADR 0002 §2 originally named a narrow set: `gcloud billing`, `gcloud iam`, `gcloud projects`, and commands naming the prod project ID. **ADR 0004 broadened the hard limit** — agents now never run *any* `gcloud`, `bq`, `terraform`, or git-push/merge commands at all. ADR 0004's full scope is what matters.

Deny rules landed, both for Bash and PowerShell:

- `gcloud *`
- `bq *`
- `terraform *`
- `git push *`
- `gh pr merge *`
- `gh pr close *`

Deliberately not denied:
- `git commit`, `add`, `status`, `log`, `diff`, `switch`, `branch` — agent needs these daily
- `gh pr create`, `gh pr list`, `gh api <read endpoints>` — agent proposes PRs and reads repo state
- `uv`, `pytest`, `ruff`, `mypy`, `sqlfluff`, `dbt parse` (local, no BQ) — local dev loop

The real safety net is still ADR 0004 (no GCP credentials on the agent machine, author runs every command). These rules are belt-and-suspenders.

### 6.2 One-shot permission

`.claude/settings.json` is normally outside the agent's write allowlist (CLAUDE.md "Agent hard limits"). Author granted a specific in-session permission for this one edit. `docs/roadmap.md` records the deny-rules bullet closed and the broadening.

## 7. Deferred Items

- **B11 verifiers landing with M4** — contract ↔ `schema.yml` diff, `full_refresh: false` scanner, `dbt build --empty` CI job (as a real required check, not just the hello_world measurement). Each gets a drill PR + ruleset edit when its target files land.
- **B11 verifiers landing with M5** — access matrix ↔ Terraform diff, retention / soft-delete / cleanup-policy scanner, dev-dataset-expiration scanner.
- **Dev spike items 1, 3, 5** — full item 2 (real-FROM model), items 1 (storage incl. time travel), 3 (JSON-column reads), 5 (`insert_overwrite` incremental) all need M3's real raw data.
- **Dev spike item 6** — buildpack image sizes, at M7 cutover.
- **`killswitch/deploy.sh` grant fix** — still open in `OPEN_LOOPS.md`; add `serviceusage.serviceUsageConsumer` grant so cutover-day deploys don't repeat Session 09's by-hand step.
- **CI status checks on `protect-main`** — author action still pending from the `OPEN_LOOPS.md` list; same pattern as `protect-build-agentic`, just on a different ruleset.
- **M3 ingest** — now the next active work. `s1_gharchive_hour_to_gcs_parquet`, `s2_gharchive_gcs_parquet_to_bq_raw`, Great Expectations in-ingest, `raw_ingest_audit`, test-first per ADR 0003.

## 8. Files Changed

**Added:**

- `.github/workflows/drill_b11_workflow_policy.yml` (drill #55 plant; file lives on the closed branch, not on `build/agentic`)
- `tests/drill_b11_commit_paths_test_side.md` + `ingest/drill_b11_commit_paths_code_side.md` (drill #58 plants; same — on closed branch only)
- `tests/test_drill_b11_red_proof.py` (drill #59 plant; same)
- `docs/drill_b11_doc_commands.md` (drill #57 plant; same)
- `dbt/dbt_project.yml` (D2)
- `dbt/profiles.yml` (D2)
- `scripts/dev_spike_parquet_load.py` (item 4 script)
- `scripts/dev_spike_dbt_empty_billing.py` (item 2 script)
- `documentation/Session10_20261203_m2_closeout_drills_d2_devspike.md` (this doc)

**Modified:**

- `scripts/coverage_baseline.txt` (drill #56 plant; same — on closed branch only)
- `pyproject.toml` (dbt deps added; two mypy overrides for spike scripts)
- `uv.lock` (dbt deps lock refresh)
- `killswitch/requirements.txt` (transitive-dep churn from the lock refresh)
- `.github/workflows/ci.yml` (new `dbt-build-dev` job)
- `.claude/settings.json` (deny rules added under new `permissions` key)
- `docs/roadmap.md` (M2 B11 drill tick, deny-rules tick, two change-log rows)
- `FOUNDATION_BACKLOG.md` (change-log row)
- `docs/cost_model.md` (new §2.1 with item 4 + item 2 results, strike-through on §9 items 2 and 4, three change-log rows)
- `documentation/DECISION_LOG.md` (session 10 index row, subsystem entries, outlook refresh)

## 9. External State Changed (Not in Repo)

- **`protect-build-agentic` ruleset:** five new required status checks added by the author — `workflow-policy`, `failure-mode-coverage`, `doc-commands`, `commit-paths`, `red-proof`. Each drill PR confirmed the merge button was blocked while its check was red.
- **Dev BigQuery `osp_analytics_dev` dataset:** auto-created by dbt on D2's first CI run; now contains the `hello_world` table (`select 1 as n`). Rebuilt on each successful `dbt-build-dev` job.
- **Dev GCS `osp-raw-events-dev` bucket:** item 4's spike run left no residue — the script deletes both uploaded objects on exit.
