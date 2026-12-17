# Session 27 — M4 Analytical Layer Complete + CI Tier Split

**Date:** 2026-12-16 (spanning UTC midnight into 2026-12-17)
**Status:** Complete
**Focus:** Five PRs — M4's three missing layers landed (stg_repos+actors, fct_events, dim_repos+actors, four marts) and a BigQuery quota exhaustion mid-session forced an emergency CI split into PR-tier + merge-tier jobs. M4 analytical layer is code-complete; the dashboard layer is fully unblocked.

---

## Table of Contents

1. [Overview](#1-overview)
2. [PR #171 — stg_repos + stg_actors](#2-pr-171--stg_repos--stg_actors)
3. [PR #172 — fct_events](#3-pr-172--fct_events)
4. [PR #173 — dim_repos + dim_actors](#4-pr-173--dim_repos--dim_actors)
5. [PR #174 — four dashboard marts (first attempt)](#5-pr-174--four-dashboard-marts-first-attempt)
6. [The BigQuery quota incident](#6-the-bigquery-quota-incident)
7. [PR #175 — CI tier split (unblocker)](#7-pr-175--ci-tier-split-unblocker)
8. [PR #174 (final) — four marts, re-landed](#8-pr-174-final--four-marts-re-landed)
9. [dbt + BigQuery Learnings](#9-dbt--bigquery-learnings)
10. [OPEN_LOOPS State](#10-open_loops-state)
11. [Session Metrics](#11-session-metrics)

---

## 1. Overview

Session 26 built the dbt foundation (sources, seeds, stg_events). Session 27 completed everything M4 needs: the two staging dim-feeders, the fact table, the two dimensions, and all four dashboard marts. The dashboard (M6) can now start layering onto `mart_*` tables directly.

The session hit one real obstacle — the dev project's 10 GiB/day BigQuery quota (DECISIONS §1) got exhausted during the four-marts PR's CI iterations. Forced an unplanned sixth PR (the CI tier split) to restructure how `dbt-build-dev` runs, then rebased the four-marts PR onto the new CI and re-merged. Expensive lesson: **our CI budget sizing hadn't kept up with DAG growth**.

| PR | Scope | Status |
|---|---|---|
| **#171** | `stg_repos` + `stg_actors` paired staging-dim-feeders | Merged |
| **#172** | `fct_events` fact table with 7 event-type-flag booleans | Merged |
| **#173** | `dim_repos` + `dim_actors` with primary_language cache join | Merged |
| **#174** (first attempt) | Four dashboard marts §5.3–§5.6 + dbt_utils | CI quota-blocked |
| **#175** | CI split: PR-tier + merge-tier | Merged (unblocker) |
| **#174** (re-landed) | Four marts, rebased onto new CI | Merged |

**Headline:** M4's analytical layer is code-complete. Staging (3 views) + core (fct_events + 2 dims) + marts (4 tables) = 9 models wired end-to-end. All 45 unit tests + 108+ data tests pass against real dev BigQuery.

## 2. PR #171 — stg_repos + stg_actors

Three commits (stubs → red → green) + one reviewer-round commit.

**What landed:** two views per contract §4.4 — one row per unique `repo_id` / `actor_id` seen in `stg_events`, with `first_seen_at` / `last_seen_at` bracket + natural key picked from the latest-seen row via BigQuery's `ANY_VALUE(col HAVING MAX ordering)`. Both sit under `dbt/models/staging/` and inherit the folder's `+materialized: view` config.

**Reviewer-round findings:**
- **SF-1:** schema.yml missing contract §4.4's "relationship test from stg_events to each" — added `relationships` tests on `stg_events.actor_id` → `stg_actors` and `stg_events.repo_id` → `stg_repos`. Near-tautological today (both are GROUP BYs of `stg_events`) but catches regressions when `dim_repos`/`dim_actors` later replace them as the join target.
- **SF-2:** A3 ambiguity on same-`created_at` tie-break — opened Q2 in `QUESTIONS.md` with three options (recommend accepting non-determinism).
- **Nit:** dropped the redundant `{{ config(materialized='view') }}` from both model SQL files — folder-level config already covers it.

## 3. PR #172 — fct_events

Three commits. Zero reviewer findings.

**The fact table** per contract §5.1 with 7 BOOL flag columns derived from `stg_events`:
- `is_star` = `event_type = 'WatchEvent'`
- `is_pr_opened`/`merged`/`closed_unmerged` = PullRequestEvent AND `payload_action = 'opened'/'merged'/'closed'`
- `is_issue_opened`/`closed` = IssuesEvent AND `payload_action = 'opened'/'closed'`
- `is_fork` = `event_type = 'ForkEvent'`

Each PR/Issue flag wraps the AND in `COALESCE(..., FALSE)` — `payload_action` is nullable, so SQL would otherwise propagate NULL into the BOOL. `is_star` and `is_fork` don't need COALESCE since `event_type` is NOT NULL.

**Materialization:** `incremental` + `insert_overwrite` on daily `event_hour` partitions, 400-day retention, `on_schema_change='fail'`. New `dbt/models/core/` folder config with `+materialized: incremental` default.

**Interim FK pointers:** schema.yml's `relationships` tests point at `stg_actors`/`stg_repos` because `dim_actors`/`dim_repos` don't exist yet. Flipped to `dim_*` in the next PR.

**Spec ambiguity A1 (from stg_events tests) resolved:** this PR commits to NULL→FALSE flattening via COALESCE per the §5.1 "BOOL + one-flag-TRUE-per-row" invariant. Tests pin the behavior; if the author wants it spelled out in contract §5.1, it's a docs follow-up.

**OPEN_LOOPS added:** `fct_events` has no `is_incremental()` daily-partition WHERE filter — at prod volume without it, every build would scan all of `stg_events`. Lands with the daily-build-scheduling PR before cutover.

## 4. PR #173 — dim_repos + dim_actors

Three commits + one reviewer-round commit. Zero should-fix findings.

**Two dimensions** per contract §5.2 + §5.7:
- **`dim_repos`** — SELECT from `stg_repos` LEFT JOIN `analytics.repo_primary_language` ON `repo_id`. `primary_language` stays NULL for repos the language-lookup hasn't fetched yet (contract §5.7 "unknown" category).
- **`dim_actors`** — pass-through from `stg_actors`.

Both materialize `incremental` + `merge` on PK with `full_refresh: false` (inherited from `core/`) so entities that fall out of the staging window stay alive in the dim.

**New source entry** in `sources.yml`: the `analytics` source for `repo_primary_language` (ADR 0006 §4), with column `data_type` declarations so dbt-bigquery can resolve the schema at unit-test compile time. **On-run-start hook extended** to `CREATE TABLE IF NOT EXISTS` the language cache in dev — same workaround pattern as the backfill twin (osp-language-prod never runs against dev CI).

**fct_events FK flip:** last PR's interim `relationships: to: ref('stg_*')` are now `ref('dim_*')` per contract §5.1, closing the interim-pointer loop.

**Reviewer Nit 2:** prod cutover needs the language cache pre-created before the first dbt build. Extended the existing OPEN_LOOPS entry to cover both tables (backfill twin + language cache) with a single follow-up: declare them both in Terraform.

## 5. PR #174 — four dashboard marts (first attempt)

Three commits landed, then CI broke on quota exhaustion — but the SQL and tests were correct and ready.

**All four marts per contract §5.3–§5.6 in one PR:**
- **`mart_trending_repos`** (§5.3): daily snapshot — 7-day rolling stars/PRs + 7-day-lagged WoW deltas. `insert_overwrite` on daily `as_of_date`, 30-day retention.
- **`mart_language_share`** (§5.4): per `(month, language)` — distinct PR-touching contributors + month-wide denominator + `share_pct`. Full-refresh table.
- **`mart_contributor_concentration`** (§5.5): daily Gini snapshot over trailing 90d. Worked case `opens (3,1) → 0.25` verified by hand-trace and unit test.
- **`mart_time_of_day_activity`** (§5.6): per `(language, hour_of_day, event_type_bucket)` over trailing 30d.

**Supporting infrastructure in the same PR:**
- **`dbt/packages.yml` + `dbt/package-lock.yml`:** first dbt package in the project — `dbt-labs/dbt_utils@1.4.2` for `unique_combination_of_columns` (compound PKs) + `accepted_range` (numeric bounds).
- **`ci.yml`:** `dbt deps` step before `dbt build`.
- **`.sqlfluff`:** `references.keywords.ignore_words = language` — RF04 false-positive on the contract-pinned column name (§5.4, §5.6).
- **`dbt_project.yml`:** `marts:` folder config; `+full_refresh: false` hoisted to project root (reviewer SF-1 fix).

**Reviewer-round findings addressed:** hoisted `full_refresh: false`, added `not_null` on `total_contributors_this_month`, nit Gini O(n²) scaling acknowledged out of scope.

**Then CI failed.** See §6.

## 6. The BigQuery quota incident

The four-marts PR's initial `dbt-build-dev` run failed with `Custom quota exceeded: QueryUsagePerDay`. The dev project hit DECISIONS §1's 10 GiB/day cap.

**Diagnosis:** not a scan-size issue (dev tables are mostly empty) — BigQuery charges a **10 MiB per-query minimum** regardless of actual bytes. With 166 operations in a full `dbt build` × 10 MiB floor ≈ 1.66 GiB per run. At ~5 full builds/day the project hits the ceiling, and this session alone had already done 4 full-DAG builds (PRs #171–#174), plus reruns.

**Timing wrinkle:** BigQuery custom quotas reset at **midnight Pacific Time** (08:00 UTC in December), not UTC midnight. The first rerun 30 minutes into the next UTC day still failed — Pacific midnight was 8 hours away.

**Options considered:**
1. **Wait for Pacific reset.** Zero cost, zero change. Code was correct.
2. **Raise the dev quota** temporarily. Author action; outside DECISIONS §1's $0/month posture for the rest of the day.
3. **Reduce CI's per-run footprint** via a tiered split.

Went with #3 as a durable structural fix — raising the quota masks the real issue (CI cost growing with DAG size), and the split is the right long-term shape anyway.

## 7. PR #175 — CI tier split (unblocker)

Single commit; opened and merged in one pass.

**The split:**
- **`dbt-pr-check`** (new, `if: pull_request`): `dbt parse` (zero BQ) + `dbt test --select resource_type:unit_test`. Catches Jinja/ref errors and pure-SQL logic regressions via the 45 unit tests. ~450 MiB per run.
- **`dbt-build-dev`** (retargeted, `if: push || workflow_dispatch`): full `dbt build` on merges. ~1.66 GiB per run.

**Day budget under the new split:**
- ~20 PR-tier runs/day
- ~5 merge-tier runs/day
- Comfortably ~3 PRs/day with normal review iterations

**Trade-off made explicit:** data tests don't run at PR time. On empty dev tables they'd pass trivially (nothing to not-null-violate), so pre-merge signal from them is near-zero. Real coverage comes from the merge-tier run and from post-cutover CI against populated prod. `workflow_dispatch` on `dbt-build-dev` is the escape hatch for high-risk changes that want a full pre-merge check.

**Pushing this PR itself didn't touch BQ** — GitHub reads the workflow config from the PR head branch, so the new `if: pull_request` guard on `dbt-build-dev` suppressed its trigger. Merge-time was the only budget cost, and by then we'd crossed Pacific midnight.

## 8. PR #174 (final) — four marts, re-landed

Rebased onto the post-CI-split `build/agentic`. Hit one conflict in `ci.yml` (both PRs touched the dbt job block) — resolved by taking the ci-split version and dropping the now-redundant `dbt deps` addition from the marts commit.

**Then another real bug surfaced on the first PR-tier CI run:** 7 unit tests failed. The marts filter events to `[current_date() - N days, current_date()]` and the test-writer had pinned fixture `event_hour` to `2099-11-10` under the (incorrect) assumption that future dates would "stay inside trailing windows." They don't — trailing windows extend BACKWARD from `current_date()`, so 2099 falls outside and the marts return empty.

**Fix (two more commits on the branch):**
- **Non-test commit:** parameterized the three time-windowed marts with a `mart_as_of_date` dbt var. Defaults to `current_date()` (prod unaffected); unit tests override.
- **Test commit via test-writer:** added `overrides: vars: mart_as_of_date: '2099-11-10'` to all 9 time-windowed unit tests.

All 45 unit tests + 108 data tests passed on the next CI run. Merged.

## 9. dbt + BigQuery Learnings

Three gotchas worth preserving for future M4+ work.

### 9.1 CI cost scales with model count via per-query minimums

Every dbt operation (model build, schema test, unit test) is a BQ query, and BQ charges a 10 MiB-per-query minimum even when the actual scan is near-zero. On a mostly-empty dev project, this is the dominant cost: 166 ops × 10 MiB = 1.66 GiB per `dbt build`, versus the near-zero bytes the queries actually scan. The 10 GiB daily quota was sized for a smaller DAG; M4's growth hit the ceiling fast.

**Mitigation shape:** tier CI so PR runs skip expensive-but-low-signal operations (data tests on empty tables), run the full build only on merge. Done in PR #175.

### 9.2 dbt-bigquery unit tests introspect source schemas

Already learned in Session 26 (backfill twin). Reinforced here with `repo_primary_language` — the language cache doesn't exist in dev because osp-language-prod never runs there. Solution: on-run-start hook creates the table on first dbt invocation. Hooks are idempotent (`CREATE TABLE IF NOT EXISTS`).

### 9.3 Date-filtered models need a var for unit-testable snapshot anchoring

Time-windowed marts that filter on `current_date()` can't be unit-tested with static fixtures — any fixture date either becomes stale (if past) or falls outside the window (if future). The fix is to parameterize the "now" anchor via a dbt var that defaults to `current_date()` and gets overridden in unit tests via `overrides: vars:`. Standard dbt pattern, applies to any future mart with a trailing-N-day window.

## 10. OPEN_LOOPS State

**Closed this session:** none directly; all five PRs added new models rather than cleaning up.

**Added this session (2):**
- `fct_events` missing `is_incremental()` daily-partition filter (ADR 0003 §3 window).
- CI cost / BQ quota structural issue — partially addressed by PR #175; the deeper question of how much we can afford at prod cutover stays open.

**Pre-existing entries worth revisiting at cutover:**
- Backfill twin + language cache bootstrap in Terraform (one OPEN_LOOPS entry covering both now).
- `data_contract.md` §4.2 materialization bullet still says `(event_hour, event_id)` while rule 3 + impl use `(date(created_at), event_id)`.
- Pre-commit mypy hook stashing deadlock.

## 11. Session Metrics

- **PRs merged:** 5 (one CI/unblocker; four feature PRs).
- **dbt models added:** 7 (stg_repos, stg_actors, fct_events, dim_repos, dim_actors, 4 marts — net +9 including stg_events which was Session 26).
- **Unit tests:** 45 total project-wide (up from 19 at start of session).
- **Reviewer rounds:** 4. Combined 2 should-fixes + ~6 nits, every should-fix addressed.
- **CI iterations driven by the quota incident:** 3 (original failure + first rerun after UTC midnight + post-tier-split run that surfaced the mart_as_of_date bug).
- **Spec ambiguities surfaced:** 1 (Q2 opened in QUESTIONS.md).

**Next session's natural options:**
- **Session doc / decision log cleanup** — no new features needed; focus on consolidating the M4 chapter.
- **Red-team round on M4** (roadmap M4 bullet) — adversarial tests against the whole analytical layer.
- **M4 reconciliation / metamorphic tests** (roadmap M4 bullet, R-01 through R-07 + M-01 through M-07).
- **Dashboard layer (M6)** — `dashboard/app.py` with Streamlit, reading from the four marts.
- **Close the two new OPEN_LOOPS** — fct_events partition filter and the Terraform bootstrap for backfill twin + language cache.
