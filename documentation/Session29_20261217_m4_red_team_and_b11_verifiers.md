## Session 29 - M4 Red-Team Round + B11 Verifiers; Second Daily-Quota Incident

**Date:** 2026-12-17
**Status:** Partial - six PRs merged, one parked (PR #186 `dbt-build-empty` awaiting Pacific-midnight BQ-quota reset). Final verifier + m4-done tag land in Session 30.
**Focus:** M4 red-team capstone across two scope tiers, two of three B11 M4 verifiers landed, one operational-policy widening and one docs-drift fix. Daily BQ-quota exhaustion hit again, this time from merge-velocity rather than PR-churn - new structural learning for cutover.

---

## Table of Contents

1. [Overview](#1-overview)
2. [PR #183 - M4 red-team round 1 (ingest layer)](#2-pr-183--m4-red-team-round-1-ingest-layer)
3. [PR #184 - M4 red-team round 2 (dbt layer)](#3-pr-184--m4-red-team-round-2-dbt-layer)
4. [PR #185 - B11 M4 verifier 1 (`full_refresh: false` scanner)](#4-pr-185--b11-m4-verifier-1-full_refresh-false-scanner)
5. [PR #186 - B11 M4 verifier 2 (`dbt-build-empty`) parked](#5-pr-186--b11-m4-verifier-2-dbt-build-empty-parked)
6. [The second daily-quota incident](#6-the-second-daily-quota-incident)
7. [PR #187 - B11 M4 verifier 3 (contract-schema diff)](#7-pr-187--b11-m4-verifier-3-contract-schema-diff)
8. [PR #188 - lock-hook widening for red-team](#8-pr-188--lock-hook-widening-for-red-team)
9. [PR #189 - contract §4.2 drift fix](#9-pr-189--contract-42-drift-fix)
10. [Key learnings](#10-key-learnings)
11. [OPEN_LOOPS state](#11-open_loops-state)
12. [Session metrics](#12-session-metrics)

---

## 1. Overview

Session 28 closed M4's Reconciliation + Metamorphic bullet. Session 29 attacked the remaining M4 roadmap: the red-team capstone and the three B11 verifiers (contract/schema diff, `full_refresh` scanner, `dbt build --empty`) deferred from M2.

Session 28 had already surfaced the first latent production bug (the NDJSON `splitlines()` issue). Session 29's red-team round probed for more of the same shape, and a cost-sizing error on the `dbt-build-empty` CI job replayed Session 27's quota-exhaustion lesson with a new wrinkle.

| PR | Scope | Status |
|---|---|---|
| **#183** | M4 red-team round 1 - ingest layer | Merged |
| **#184** | M4 red-team round 2 - dbt layer | Merged |
| **#185** | B11 M4 verifier 1 - `full_refresh: false` scanner | Merged |
| **#186** | B11 M4 verifier 2 - `dbt-build-empty` CI job | **Parked** (daily BQ quota - Pacific midnight reset) |
| **#187** | B11 M4 verifier 3 - contract-schema diff | Merged |
| **#188** | Widen `red-team` lock-hook to three adversarial surfaces | Merged |
| **#189** | Contract §4.2 dedupe-partition drift fix | Merged |

**Headline:** M4 red-team round complete (6 attempts across both rounds, 0 genuine breaks). Two of three B11 M4 verifiers are required-check-ready. Session 30 (post-quota-reset) closes the last verifier and tags `m4-done`.

**Second structural quota lesson:** Session 27's CI tier split protects against PR-churn cost (unlimited iterations on one PR). Session 29 showed it does NOT protect against merge-velocity cost: each merge fires `dbt-build-dev` at ~1.66 GiB, and with 4+ merges in a session the daily 10 GiB cap is reachable through the merge tier alone. Not a cutover blocker (prod won't merge PRs at 4/day) but worth tracking.

## 2. PR #183 - M4 red-team round 1 (ingest layer)

Three attempts against the pytest-runnable ingest seam that feeds `stg_events` -> `fct_events` -> marts. Stop rule (3 consecutive no-breaks) met immediately.

| # | Target | Attempt | Outcome |
|---|---|---|---|
| 1 | FM-07 | New event type `WorkflowRunEvent` (not on §4.3 whitelist) passes ingest verbatim; §3.3 says dbt's `accepted_values` warn is the alarm, not ingest filtering. | no-break |
| 2 | §4.1 / §5.1 | Empty `payload = {}` on a PullRequestEvent clears FM-06's not-null check; downstream `JSON_VALUE(payload, '$.action')` returns well-defined NULL; §5.1's `COALESCE(..., FALSE)` lands FALSE. | no-break |
| 3 | §5.1 | `payload.action = ["opened"]` (JSON array, not string) rounds through ingest; downstream `JSON_VALUE` returns NULL on non-scalars. | no-break |

Three new pytest files under `tests/adversarial/`, one commit (squashed).

## 3. PR #184 - M4 red-team round 2 (dbt layer)

Three attempts against the dbt model layer. Round 1 deferred this scope; round 2 covered it, with a scope constraint worth noting.

**Lock-hook restriction surfaced.** The `red-team` subagent was locked to `tests/adversarial/` only. For dbt-layer attempts, the subagent couldn't write `dbt/tests/` (singular tests) or `dbt/models/**/_unit_tests.yml` (unit tests). It pivoted to **pytest static-SQL assertions** against the mart SQL files - grep-style shape checks that catch regressions in the SQL (wrong window, wrong filter, byte-mangling function on `repo_name`) without a BQ connection. Flagged as an OPEN_LOOP; PR #188 widened the hook to fix it post-hoc.

| # | Target | Attempt | Outcome |
|---|---|---|---|
| R2-1 | §4.6 Unicode x §5.3 | `mart_trending_repos.sql` must project `repos.repo_name` with no SPLIT/TRIM/REGEXP_REPLACE/SUBSTR applied. | no-break |
| R2-2 | §5.3 trending window | `daily_counts` scans 14 days (`interval 13 day`) with no HAVING/WHERE gate on `stars_7d > 0`. | no-break |
| R2-3 | §5.5 vs §5.4 | `mart_contributor_concentration`'s `opens_per_actor` filters strictly on `is_pr_opened`, not OR-ed with `is_pr_merged`. | no-break |

Three new static-SQL pytest files under `tests/adversarial/`, three commits. Merged after a quick M4_ROUND.md rebase against round 1's merged version.

**Both rounds combined:** 6 attempts, 0 breaks. Reasonable signal for an M4 capstone - the pipeline survived adversarial probing at both ingest-feed and dbt-mart tiers against both the shape-level and content-level attacks a static or pytest harness can express. Execution-semantics attempts (compound-PK collisions, float-rounding gini edges, NULL-propagation through dbt's unit-test framework) are still gated by whether a future round widens scope into `dbt/models/**/_unit_tests.yml` paired fixtures.

## 4. PR #185 - B11 M4 verifier 1 (`full_refresh: false` scanner)

Cost model §7 requires every dbt incremental model to inherit `full_refresh: false` so a scheduled full refresh can't accidentally scan `fct_events`'s 400-day retention or re-apply snapshot-mart windows.

**Scanner shape:**
- `check_project_default(path)`: reads `dbt/dbt_project.yml`, requires an exact `+full_refresh: false` line (any variation - `True`, `TRUE`, missing - violates).
- `check_model_files(models_dir)`: regex-scans every `dbt/models/**/*.sql` for `full_refresh=True` in a `{{ config(...) }}` block (case-insensitive, quoted or not; mechanical shape check, doesn't parse Jinja).
- `main()`: runs both against repo-root defaults, prints violations to stderr, returns 0/1.

Four-commit PR: stub (NotImplementedError) -> 15 red tests pinning both invariants -> green implementation -> CI wire-up as `full-refresh-false` job. Current state: 0 violations, exit 0.

After merge, awaits a planted-bad-input drill PR from the author to confirm the job goes red and get added to the `protect-build-agentic` required-check list.

## 5. PR #186 - B11 M4 verifier 2 (`dbt-build-empty`) parked

The second B11 verifier was supposed to be a cheap new CI job that runs `dbt build --empty` against dev BQ on every PR. The initial sizing was wrong by ~20x, surfaced in the first CI run.

**First attempt - `dbt build --empty`:** One job entry in `.github/workflows/ci.yml`, PR-tier, WIF-authed. Estimated cost ~90 MiB (9 models x 10 MiB BQ per-query floor). First CI run tripped the daily 10 GiB quota: `dbt build --empty` doesn't just compile 9 models - it runs **190 operations** (5 incremental + 2 hooks + 2 seeds + 3 tables + 115 data tests + 60 unit tests + 3 views), each paying the 10 MiB floor, so ~1.9 GiB per run. Essentially as expensive as the merge-tier full build.

**Fix (one commit):** scope to `dbt run --empty` instead. That drops the operation count to 11 (just models + hooks) and the cost back to ~90 MiB. Unit tests already run with 0 BQ cost in `dbt-pr-check`; data tests run in merge-tier `dbt-build-dev`; the pre-merge gap `--empty` fills is "does the model SQL compile against the real BQ schema," which `dbt run --empty` answers. Job name stays `dbt-build-empty` because that's what the roadmap M4 B11 bullet named it; the comment block explains the deviation.

**Still parked.** The fix itself is correct, but today's daily quota was already burned by prior merges in this session (see §6). CI re-runs hit the quota again immediately. PR left open with branch `feat/b11-dbt-build-empty` (commit sha on `cbfbfa8` + fix `eb52f5e`); Session 30 merges after Pacific-midnight reset.

## 6. The second daily-quota incident

Same mechanism as Session 27's quota incident, different cause.

**Session 27:** one PR hammered the quota with CI retries on the full `dbt build` (merge-tier) job during mid-session iteration. Fix: tier-split CI so only merges fire the expensive build.

**Session 29:** the tier split is working - PR-tier stayed cheap. But **every merge to `build/agentic` fires `dbt-build-dev` at ~1.66 GiB**. Session 29 merged 6 PRs. 6 x 1.66 GiB = 10 GiB. Add two failed `dbt-build-empty` attempts (~2 GiB total before the `run --empty` fix) and we were over the daily cap by mid-afternoon.

New structural lesson: **merge-tier cost x high-merge-velocity session = quota exhaustion**, even with S27's tier split. Not a cutover blocker (prod won't merge PRs at 4/day; one daily scheduled build sits well inside the 10 GiB budget). Worth a future OPEN_LOOP for state-selector scoping on `dbt-build-dev` - running only changed models + descendants would cut per-merge cost ~5-10x and absorb high-velocity portfolio-build days.

## 7. PR #187 - B11 M4 verifier 3 (contract-schema diff)

Compares the column name sets declared in `docs/data_contract.md` §5.3-§5.6 (marts) against `dbt/models/marts/schema.yml`. A column added to one surface without the other is a drift bug. No BQ cost.

**Scanner shape:**
- `parse_contract_mart_columns(text)`: finds `### 5.N \`mart_name\`` headings (N in {3,4,5,6}), scans forward collecting first-column values of the next markdown table (backtick-quoted identifiers). Table scan ends on first non-table line so trailing prose doesn't accrete columns. Non-mart tables (e.g. §5.9 metamorphics) are ignored.
- `parse_schema_mart_columns(text)`: `yaml.safe_load`, walks `models[*].columns[*].name`. Returns every model found; the diff does the filtering.
- `diff_column_sets(contract, schema)`: set-based, order-insensitive. Reports marts missing from either side, and per-shared-mart column divergence in either direction.
- `main()`: reads the real files, exits 0 or 1. Current state: 0 violations.

**Scope limits documented:**
- Marts only (§5.3-§5.6 use markdown tables). §5.1 `fct_events` and §5.2 `dim_*` describe columns as inline prose; CODEOWNERS review carries drift-detection there until a prose parser lands.
- Column name set only, not types or nullability. Most `schema.yml` columns have no `data_type`; a type diff would warn on absence rather than disagreement. Names are the dominant drift risk.

Four-commit PR (stub -> red -> green -> CI wire). CI job uses `uv` (not bare `python3`) because the script imports PyYAML.

## 8. PR #188 - lock-hook widening for red-team

Closes the OPEN_LOOP from PR #184's scope note. `red-team` subagent now writes three adversarial surfaces instead of just one:

- `tests/adversarial/` (pytest adversarials - unchanged)
- `dbt/tests/` (singular dbt tests, for reconciliation-under-corruption attempts)
- `dbt/models/*/_unit_tests.yml` (paired unit-test metamorphic / edge-case attempts)

Model SQL, normal unit tests, integration tests remain denied - those are test-writer territory for the normal TDD loop.

Two-commit PR: 7 red assertions on `test_red_team_writes_only_adversarial_tests` -> hook change (added `_RED_TEAM_PREFIXES` tuple + `_RED_TEAM_UNIT_TESTS` regex, widened the `who == "red-team"` branch). 56 tests pass.

The next red-team round (M5 or final) can now express true dbt-unit-test adversarials, which the static-SQL assertions couldn't reach.

## 9. PR #189 - contract §4.2 drift fix

Closes an OPEN_LOOP from Session 27's reviewer-round on PR #172. The materialization bullet in `data_contract.md` §4.2 said dedupe partitions by `(event_hour, event_id)`, but shipped `stg_events.sql` partitions by `(date(created_at), event_id)` - matching rule 3 of the same section ("an `event_id` already kept for *that day*"). Per-day scope is the correct one and what unit tests pin.

Updated the bullet to describe the per-day partition and note the FM-09 reason it's practically equivalent to per-hour. Docs-only, 5 insertions / 3 deletions.

**Red-proof detour.** First CI run failed `red-proof` with "The PR changes tests but no tests-only commit proves them red" - despite the PR touching only `docs/`. Cause: PR opened before PR #188 (lock-hook) merged, so the stale `base.sha` on this PR's event made red-proof see #188's test-file changes as if they were in this PR. Fix: rebase onto current `build/agentic` with `--force-with-lease`. Fresh base.sha, red-proof went green.

## 10. Key learnings

**(1) Cost-sizing: dbt subcommand choice dominates PR-tier BQ cost.** `dbt build --empty` runs every resource - models, tests, unit tests, seeds, hooks. Each pays BQ's 10 MiB-per-query floor regardless of `--empty`. At current DAG size that's ~190 operations x 10 MiB = ~1.9 GiB. `dbt run --empty` scopes to just models + hooks (~11 operations, ~100 MiB). For a pre-merge schema check, `dbt run --empty` is the right scope; unit tests already run free in `dbt-pr-check`, data tests run in merge-tier. The naming of the roadmap bullet ("dbt build --empty") was aspirational, not correctly cost-sized.

**(2) Merge-velocity trips tier-split quota protection.** Session 27's CI tier split prevented single-PR churn from blowing quota but didn't anticipate many-PR days. Six merges x ~1.66 GiB = 10 GiB exactly - any additional usage (PR-tier `dbt-build-empty` first run) pushes over. Prod won't see this because it merges much more slowly, but portfolio-build cadence can. Potential future mitigation: state-selector scoping on `dbt-build-dev` (only changed models + descendants) would cut per-merge cost ~5-10x.

**(3) Red-proof + stale base.sha interaction.** A PR opened before another PR merges, reaching CI after that merge, can have a stale `base.sha` that makes `base..head` include the OTHER PR's changes. If the other PR touched tests, red-proof on the first PR will see those test changes without a tests-only commit in the first PR's own range - false positive. Fix: rebase + `--force-with-lease`. Worth watching for in high-velocity sessions.

**(4) Lock-hook scope matters for subagent adversarial reach.** The `red-team` subagent's write permissions were narrower than its mission required. Session 29's round 2 adapted (pytest static-SQL), but execution-semantics attacks were out of reach. Widening the hook post-hoc (#188) unlocks those for M5's red-team. A more general principle: subagent scope should fit the subagent's mission, and when the fit breaks it's the hook that's wrong, not the subagent.

**(5) Doc drift is a slow leak.** The §4.2 materialization-bullet drift sat in OPEN_LOOPS since Session 27 - noticed by a reviewer, deferred as cheap, not blocking. Two sessions later it was still there. Verifier tooling (PR #187 contract-schema diff) catches mechanical drift but not prose drift. Still an argument for moving §5.1 / §5.2 column descriptions to markdown tables so the contract-schema diff can cover them too.

## 11. OPEN_LOOPS state

**New this session (land in Session 30 doc or later):**

- B11 M4 required-check-list updates: once PR #186 lands, add `full-refresh-false`, `dbt-build-empty`, and `contract-schema-diff` to the `protect-build-agentic` required-check list (author task, per the drill pattern).
- Drill PRs for all three B11 M4 verifiers: plant bad inputs, confirm each check goes red, close drill unmerged. Author task.
- State-selector scoping on `dbt-build-dev` - cut per-merge BQ cost ~5-10x by running only changed models + descendants. Not urgent; absorbs future high-merge-velocity days.
- Prose parser for `data_contract.md` §5.1 / §5.2 column descriptions, or convert those sections to markdown tables so the contract-schema diff (PR #187) can extend to cover them.

**Closed this session:**

- `red-team` subagent restricted to `tests/adversarial/` (#188 widened it).
- `data_contract.md` §4.2 materialization-bullet drift (#189 fixed).

**Existing items still open:**

- `fct_events` incremental partition filter - lands with daily-build-scheduling PR before cutover.
- Dev-only `on-run-start` hooks for `raw_gharchive_events_backfill` + `repo_primary_language` - long-term cleanup is Terraform ownership.
- Pre-commit mypy stashing deadlock - non-urgent.
- Q2 in QUESTIONS.md: stg_repos/stg_actors tie-break on same-`created_at`.

## 12. Session metrics

- **PRs merged:** 6 (#183, #184, #185, #187, #188, #189). One parked: #186.
- **PR branches still open:** `feat/b11-dbt-build-empty` (PR #186, awaiting quota reset).
- **Lines added:** ~1,300 (scripts + tests + CI config + docs changes).
- **Production code changed:** 1 line (the `dbt build` -> `dbt run` subcommand swap in the empty-check CI job). No model code touched; no ingest code touched.
- **Latent bugs caught by new tests:** 0 (all 6 red-team attempts no-break; M4 analytical layer survives both rounds).
- **CI tier splits forced:** 0 (the S27 split remained structurally correct; this session's quota exhaustion was from merge velocity, not PR churn).
- **BigQuery quota consumed:** ~10+ GiB (hit the cap).
- **New verifiers wired to CI:** 2 of 3 B11 M4 checks landed (`full-refresh-false`, `contract-schema-diff`). Third (`dbt-build-empty`) parked.
- **Subagent sessions spawned:** 6 (test-writer x 4 for B11 PRs' red tests; red-team x 2 for M4 round 1 + round 2).

**M4 roadmap state after Session 29 (partial):**
- [x] Staging, core, dimension, mart models (S26-S27)
- [x] Language lookup (a) Python package (S14)
- [ ] Language lookup (b) BQ swap integration (needs dev BigQuery)
- [ ] Language lookup (c) Terraform (lands with M5)
- [~] B11 verifiers landing with M4 targets (2 of 3 merged; `dbt-build-empty` parked)
- [x] Four marts match contract - checked by schema.yml and unit tests (S27)
- [x] Reconciliation and metamorphic tests (S28)
- [x] **Red-team round (S29)** <- this session

Session 30 (post-Pacific-midnight-reset) merges `dbt-build-empty`, after which M4 can tag `m4-done` once the author runs the three B11 drill PRs and adds the required checks.
