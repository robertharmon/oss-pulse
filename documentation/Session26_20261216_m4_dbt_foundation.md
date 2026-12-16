# Session 26 — M4 dbt Foundation: D2 Close, Sources + Seeds, stg_events

**Date:** 2026-12-16
**Status:** Complete
**Focus:** Three PRs — D2 (hello-world dbt + CI) closed retroactively, `gharchive` source + suppression-list seeds landed, and the first real staging model `stg_events` with 11 dbt unit tests. M4 model work has an actual foundation now.

---

## Table of Contents

1. [Overview](#1-overview)
2. [PR #167 — D2 closed retroactively](#2-pr-167--d2-closed-retroactively)
3. [PR #168 — gharchive source + suppression-list seeds](#3-pr-168--gharchive-source--suppression-list-seeds)
4. [PR #169 — stg_events with 11 unit tests](#4-pr-169--stg_events-with-11-unit-tests)
5. [Learnings on dbt + BigQuery](#5-learnings-on-dbt--bigquery)
6. [OPEN_LOOPS State](#6-open_loops-state)
7. [Session Metrics](#7-session-metrics)

---

## 1. Overview

M4 had been stalled on dbt scaffolding since Session 10's PR #61 landed the walking-skeleton model. This session closed the retrospective gap (D2 actually works), landed the two foundations every downstream staging/dim/fct model depends on, and shipped the first real staging model end-to-end.

| PR | Scope | Commits | CI iterations | Status |
|---|---|---|---|---|
| **#167** | Retroactive D2 close: tracker status flipped, provenance notes added (no code) | 1 | 0 | Merged |
| **#168** | `gharchive` source definition + `actor_suppressions` / `repo_suppressions` seeds | 3 (feat + reviewer fixes + sentinel-row fix after CI exposed the dbt-bigquery empty-seed gotcha) | 2 | Merged |
| **#169** | `stg_events` staging view — union raw ∪ backfill → latest-successful-attempt join → suppressions → range filter → dedupe → `JSON_VALUE` extract. 11 dbt unit tests. | 7 (stubs + red + canary stub + green + reviewer-round tests + reviewer-round impl + two CI fix-ups) | 3 | Merged |

**Headline:** the dbt foundation layer is real now. Stubs → red → green → reviewer discipline survived the shift from Python to SQL + YAML. Seventh Protocol-first application doesn't apply here (dbt doesn't have Protocol seams), but the pattern of "shape the surface first, write failing tests, implement last" carried over.

## 2. PR #167 — D2 closed retroactively

One docs-only commit flipping `FOUNDATION_BACKLOG.md` D2 from `[ ]` to `[x]` and `docs/roadmap.md`'s M2 `D1, D2, D4` bullet from `[~]` to `[x]`.

**What was stale.** PR #61 (Session 10, 2026-12-03) landed the dbt walking-skeleton scaffold and the `dbt-build-dev` CI job using Workload Identity Federation. That first green build auto-created `osp_analytics_dev` bare — which ADR 0008 Step 7 (Session 19) later imported into Terraform state. So D2's done criterion ("`dbt build` runs in CI against the dev dataset") had been met for two weeks.

The roadmap's `(D1 and D4 done; D2 needs dev BigQuery)` note was true in Session 10 but stale after Session 19. Nobody updated the trackers.

**How surfaced.** The session opened asking "is D2 unblocked?" — the right answer was to check CI rather than assume. `gh pr checks 166` showed `ci/dbt-build-dev` green at 29s; the trackers had been lying for two weeks.

**Lesson.** When the trackers say "needs X" and X has since landed, the trackers lag reality. Worth periodic sweeps where `gh pr checks` on a recent PR validates every "needs Y" claim in the trackers.

## 3. PR #168 — gharchive source + suppression-list seeds

Three commits on `feat/dbt-source-and-suppressions-seed`.

**What landed:**
- `dbt/models/sources.yml`: declares the `gharchive` source with env-driven `database` (`DBT_PROJECT`) and `schema` (new `DBT_RAW_DATASET` env var). Separates the raw-read dataset (`osp_raw_<env>`) from the model-write dataset (`DBT_DATASET` → `osp_analytics_<env>`, contract §4.2). `not_null` tests mirror the contract §4.1 REQUIRED columns.
- `dbt/seeds/{actor,repo}_suppressions.csv` + `_seeds.yml`: empty-by-default removal-list seeds per security.md §2.2 with `not_null` + `unique` tests.
- `dbt_project.yml`: seeds config with cost_model §10 labels.
- `.github/workflows/ci.yml`: `dbt-build-dev` gets `DBT_RAW_DATASET=osp_raw_dev` and `OSP_ENV=dev`.
- `.github/CODEOWNERS`: adds `sources.yml`, `_seeds.yml`, and `profiles.yml` (reviewer-round should-fix).

**Reviewer-round findings (second commit):**
- *Should-fix 1:* CODEOWNERS covered `/dbt/**/schema.yml` but not sources/seeds/profiles. Added.
- *Nit 2:* `DBT_RAW_DATASET` had a dev-default while `DBT_PROJECT` had none — asymmetric with DECISIONS §6 fail-fast. Dropped the default.
- *Nit 3:* `OSP_ENV` default `dev` masked local misconfiguration. Dropped.
- *Nit 1:* replaced B11 claim on the backfill twin with an honest note about defence-in-depth.

**The dbt-bigquery empty-seed gotcha (third commit).** CI's first run with the new PR failed with "Table not found" on all four seed tests. Seeds reported `OK loaded ... INSERT 0 in 0.11s` but then the tests couldn't find the tables. Known dbt-bigquery behavior: `load_table_from_dataframe` with an empty DataFrame reports success but doesn't actually materialize a physical BQ table.

Fix: one sentinel row (`-1`) per seed. GitHub actor/repo IDs are always positive INT64, so `-1` can never collide with a real suppression. `stg_events`'s LEFT JOIN never matches on it.

**Lesson.** Empty seeds are a dbt-bigquery landmine. If a seed is "empty by default," always include at least one reserved sentinel row with semantic justification.

## 4. PR #169 — stg_events with 11 unit tests

Seven commits on `feat/dbt-stg-events`. By far the most substantial PR of the session.

**Final architecture** — six CTEs in order:
1. `raw_union` — union the two raw sources with explicit 14-column lists on both branches (schema drift between them fails at compile time).
2. `latest_successful_per_hour` — pick each hour's newest success from `raw_ingest_audit`. **Deterministic tie-break on `(finished_at desc, ingest_run_id desc)`** so M-01 (two identical runs → byte-identical staging) can't flake.
3. `filtered_to_latest` — INNER JOIN drops rows from failed/stale attempts.
4. `suppressed_removed` — LEFT JOIN + `IS NULL` against both suppression seeds (rule 1).
5. `range_filtered` — `created_at` in `[2015-01-01, now+1h]` (rule 2, FM-11).
6. `deduped` — `row_number() over (partition by date(created_at), event_id order by ingested_at asc) = 1` (rule 3, FM-10; first-ingested wins).

Final `select` extracts `payload_action` via `JSON_VALUE(payload, '$.action')` once.

**Test-first cadence.** Six-commit stubs → red → green → reviewer-round-tests → reviewer-round-impl → CI-fix-1 → CI-fix-2 sequence:

1. **Stubs commit** — zero-row view with the final column shape; `schema.yml`; `ingest` source added for `raw_ingest_audit`; staging config in `dbt_project.yml`.
2. **Red commit** (test-writer agent) — 9 dbt unit tests in `_unit_tests.yml` covering happy-path, both suppressions, both out-of-range boundaries, duplicate same hour, failed-attempt dropped, backfill unions in, null payload_action.
3. **Canary-stub tightening** — test-writer flagged that the zero-row stub made 5 "expect empty" tests vacuously pass. Replaced WHERE FALSE with one canary row whose required columns satisfy schema tests while forcing every unit test to fail. All 9 tests now red against the stubs state.
4. **Green impl** — the six-CTE architecture above, sqlfluff-clean (two rounds of sqlfluff fixes: leading commas on CTE boundaries, USING → ON, where-line breaks).
5. **Reviewer-round tests** (test-writer agent) — two new tests from reviewer nits: `test_duplicate_cross_hour_same_day_deduped` pins per-day scope against regression to per-hour; `test_rule_precedence_suppressed_before_out_of_range` locks CTE order.
6. **Reviewer-round impl** — SF-1 (deterministic tie-break on `ingest_run_id desc`) + new OPEN_LOOPS entry for contract §4.2 documentation drift (materialization bullet still says `(event_hour, event_id)` while rule 3 and impl use `(date(created_at), event_id)`).
7. **CI fix-ups** — two iterations (see §5 Learnings below).

**Reviewer-round findings:**
- *Should-fix 1:* non-deterministic tie-break on `finished_at desc` alone. Added secondary `ingest_run_id desc` ordering.
- *Nits 3 & 4:* test-coverage gaps (cross-hour dedupe, rule precedence). Added two new tests.
- *Nit 2:* contract §4.2 doc drift. Captured in OPEN_LOOPS.

**Spec ambiguities resolved (in-file footer in `_unit_tests.yml`):**
- A1 (dedupe ordering): chose `ingested_at ASC` (first-ingested wins). Flagged for author validation.
- A2 (upper-boundary precision): chose far-future 2099 to stay clear; `CURRENT_TIMESTAMP()` evaluates once per query.

## 5. Learnings on dbt + BigQuery

Three gotchas surfaced that are worth remembering for M4's remaining models.

### 5.1 Empty seeds don't materialize (PR #168)

`dbt seed` with a header-only CSV reports success (`INSERT 0 rows`) but doesn't create a physical BigQuery table. Any downstream test or `ref()` against the seed fails with "Table not found."

**Fix:** always include at least one sentinel row. Pick a value that cannot collide with real data (negative IDs for positive-ID domains, reserved UUIDs, etc.). Document the sentinel's reserved-ness inline.

### 5.2 Unit tests introspect source schemas even when inline `data_type` is declared (PR #169)

dbt-bigquery 1.9.2's unit-test compile path calls `adapter.get_columns_in_relation()` against the source relation regardless of inline `data_type` hints in `sources.yml`. If the source doesn't exist in the warehouse, compilation fails.

This matters because `raw_gharchive_events_backfill` is designed to be ingest-created on first backfill (ADR 0003 §3), so it doesn't exist in dev CI.

**First fix attempted:** declare `data_type` on every column in the source entry. Didn't help — dbt-bigquery still goes to the warehouse.

**Final fix:** `on-run-start` hook that `CREATE TABLE IF NOT EXISTS ... LIKE raw_gharchive_events` in dev only. First dbt build creates it; subsequent builds no-op. Prod unaffected (ingest still creates the twin on first backfill).

**OPEN_LOOPS follow-up:** declare the twin in Terraform for both envs. The current hook is a dev-CI workaround; the cutover sequence might bootstrap dbt before any backfill, in which case prod needs the same shape.

### 5.3 failure-mode-coverage baseline needs manual updates (PR #169)

The `check_failure_mode_coverage` script detects when a new test covers a baseline-listed FM-ID or R-ID and demands the ID be removed from `scripts/coverage_baseline.txt`. Easy to miss — the test-writer tagged `test_out_of_range_*` with FM-11 and the suppression tests with R-02; the script flagged both as "now covered."

**Habit worth forming:** after a test-writer round adds tagged tests, run `uv run python -m scripts.check_failure_mode_coverage` locally and update the baseline in the same commit.

## 6. OPEN_LOOPS State

**Closed this session (0):** no entries closed; this session's work was foundation-laying, not cleanup.

**Added this session (2):**
- `raw_gharchive_events_backfill` only exists via the `on-run-start` DDL hook in dev. Declare in Terraform for both envs (medium priority; pre-cutover).
- `data_contract.md` §4.2 materialization bullet says `(event_hour, event_id)` dedupe but the rule text + impl use `(date(created_at), event_id)`. Docs-only follow-up.

**Code entries remaining (3):**
- The backfill-twin Terraform declaration (above).
- Pre-commit mypy hook stashing deadlock (non-urgent).
- data_contract §4.2 doc drift (docs-only).

## 7. Session Metrics

- **PRs:** 3 merged (#167, #168, #169).
- **Reviewer rounds:** 2 (PR #167 skipped — docs-only; PR #168 and #169 both had reviewer-round fixes landed).
- **CI iterations:** PR #168 needed one fix after the empty-seed gotcha; PR #169 needed two fix iterations (empty backfill twin + coverage baseline).
- **dbt artifacts added:** 1 source (`gharchive`, 2 tables) + 1 source (`ingest`, 1 table) + 2 seeds + 1 staging model + 11 unit tests + 1 on-run-start hook.
- **OPEN_LOOPS velocity:** +2 added, 0 closed. The foundation-laying work creates follow-up loops naturally.

**Next session's natural options:**
- **`stg_repos` + `stg_actors`** — small `SELECT DISTINCT` models off `stg_events` (contract §4.4). Pair well in one PR.
- **`fct_events`** — the fact table with its 14+ event-type-flag booleans (contract §5.1). Bigger scope; depends on stg_events.
- **`dim_repos` / `dim_actors`** — need stg_repos/stg_actors first.
- **Terraform for the backfill twin** — closes one OPEN_LOOPS and firms up the prod cutover path.
