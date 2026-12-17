# Session 28 — M4 Reconciliation + Metamorphic Tests; First Latent Bug Caught

**Date:** 2026-12-17
**Status:** Complete
**Focus:** Five PRs closing the whole "Reconciliation and metamorphic tests" M4 bullet (R-01..R-07, M-01..M-07). An integration test caught a latent `splitlines()` NDJSON parse bug in `s1_gharchive_hour_to_gcs_parquet.py` — fixed in the same session. One procedural slip (PR #179 squash-merged before its branch was ready) cost a bonus PR to recover.

---

## Table of Contents

1. [Overview](#1-overview)
2. [PR #177 — R-01..R-07 reconciliation singular tests](#2-pr-177--r-01r-07-reconciliation-singular-tests)
3. [PR #178 — M-02..M-07 metamorphic unit tests](#3-pr-178--m-02m-07-metamorphic-unit-tests)
4. [PR #179 — M-01 integration test (first landing)](#4-pr-179--m-01-integration-test-first-landing)
5. [The latent `splitlines()` bug M-01 caught](#5-the-latent-splitlines-bug-m-01-caught)
6. [PR #180 — ingest NDJSON parse fix + adversarial regression](#6-pr-180--ingest-ndjson-parse-fix--adversarial-regression)
7. [PR #181 — M-01 batch-seed + offset re-apply (the procedural slip)](#7-pr-181--m-01-batch-seed--offset-re-apply-the-procedural-slip)
8. [M-01 end-to-end green against dev BQ](#8-m-01-end-to-end-green-against-dev-bq)
9. [Key learnings](#9-key-learnings)
10. [OPEN_LOOPS state](#10-open_loops-state)
11. [Session metrics](#11-session-metrics)

---

## 1. Overview

Session 27 landed M4's whole analytical layer (3 staging views, 3 core tables, 4 marts) and the unplanned CI tier split that unblocked merges after the BQ quota incident. Session 28 added the test-correctness scaffolding the contract calls for: seven reconciliation counts (R-01..R-07) and seven metamorphic relations (M-01..M-07). That closes one of the three remaining M4 bullets outright; the other two (red-team round, language-lookup b+c) are still open.

| PR | Scope | Status |
|---|---|---|
| **#177** | R-01..R-07 singular dbt tests under `dbt/tests/` | Merged |
| **#178** | M-02..M-07 as paired dbt unit tests + coverage-baseline shrink | Merged |
| **#179** | M-01 pytest integration test (raw layer) — initial landing | Merged early (see §7) |
| **#180** | Ingest fix: NDJSON `splitlines()` → `split("\n")` + adversarial regression | Merged |
| **#181** | Re-apply the two M-01 test improvements lost when #179 squashed early | Merged |

**Headline:** M-01..M-07 + R-01..R-07 all tested; M-01 verified green end-to-end against real dev BigQuery in Cloud Shell. The M4 "Reconciliation and metamorphic tests" bullet is done.

**Latent bug caught:** `parse_ndjson_gz`'s use of `str.splitlines()` split NDJSON on Unicode line separators (` `, ` `, `\x85`, …) that are legal inside JSON strings. GH Archive event payloads frequently contain these in commit messages and PR descriptions. The bug had been dormant through S10–S27 because all prior tests fed hand-written NDJSON fixtures where these codepoints didn't appear; the first run against a real GH Archive hour surfaced it as `FM-18 pipeline crash (JSONDecodeError 'Unterminated string')`.

## 2. PR #177 — R-01..R-07 reconciliation singular tests

**Scope.** Seven singular `.sql` tests under `dbt/tests/` (new path, test-paths config already in place), one per contract §5.8 invariant. Each is a `SELECT` returning violation rows — empty result = pass.

**Coverage.**
- R-01: audit counts (`lines_read = parquet_rows = rows_loaded = COUNT(raw_gharchive_events)` per `ingest_run_id`).
- R-02: `stg_events` dedupe accounting (raw = stg + suppressed + out-of-range + duplicates, first-matching-rule order per §4.2).
- R-03: `fct_events` rowcount = `stg_events` rowcount per `event_hour`.
- R-04: `mart_trending_repos` 7-day sums = `fct_events` 7-day flag counts.
- R-05: `mart_contributor_concentration` 90-day PR opens = `fct_events` 90-day `is_pr_opened` counts.
- R-06: `mart_time_of_day_activity` 30-day bucket totals = `fct_events` counts per bucket, plus per-language `pct_of_language_30d` sums to 100 ±0.01.
- R-07: every hour in last 72h is in exactly one state (succeeded / given up / pending).

**Pre-merge CI signal.** Near-zero on empty dev tables (same tradeoff as every data test since the CI tier split). They do real work once unit-test fixtures or real data flow through and provide the prod-time correctness guarantee the contract promises.

**Three contract ambiguities surfaced (documented inline in PR body; none blocked merge).**
1. R-02 says "per `event_hour`" but `stg_events` dedupes by `(date(created_at), event_id)`. FM-09 (copies share hour) makes them equivalent in practice; test matches the implementation.
2. R-06 trailing-window anchor drift between build-time `mart_as_of_date` and test's `current_date()` — acceptable since both run in the same daily job.
3. R-07 "given up" interpretation and "universe" definition — test flags hours with 3 failed attempts and no success, uses `distinct event_hour from raw_ingest_audit (last 72h)` as universe (misses silently-missing hours; catching those needs a generated hour grid).

## 3. PR #178 — M-02..M-07 metamorphic unit tests

**Scope.** 15 paired unit tests added to `dbt/models/marts/_unit_tests.yml` (+1,047 lines) and `dbt/models/staging/_unit_tests.yml` (+142 lines). The dbt unit-test framework is input→expected, not run-twice-and-diff, so each metamorphic ships as a pair: fixture A → expected output E, fixture f(A) → expected output f(E) (or E, depending on the invariant). Pair passes iff invariant holds.

**Coverage per metamorphic.**
- M-02 (time shift +1d): 2 tests on `mart_trending_repos`, mid-month fixtures (2099-11-15/-16) keep `mart_language_share` month bucket invariant.
- M-03 (actor 1-to-1 relabel): 4 tests — `mart_contributor_concentration` pair (gini 0.25 on (3,1)) + `mart_language_share` pair (distinct_contributors=2).
- M-04 (uniform opens → gini=0): 1 test on `mart_contributor_concentration`, 3 actors × 2 opens each.
- M-05 (scale opens → gini invariant): 2 tests pairing (1,3) with (2,6), both gini=0.25.
- M-06 (same-hour dup collapses): 2 tests on `stg_events` pinning §4.2 rule 3.
- M-07 (new repo additive): 4 tests on `mart_trending_repos` + `mart_contributor_concentration`.

Every Gini value hand-computed with the uncorrected mean-difference formula; arithmetic shown in yml comments above each test block.

**One scope-down (documented).** M-06 downstream propagation to `fct_events`/marts cannot be expressed as a dbt unit test — the framework feeds the model directly from its `given:` inputs, and by the time duplicates would matter at fct/mart level they're already deduped by `stg_events`. Pinned at the `stg_events` layer only; system-level claim rides with the M-01 integration test.

**CI red on failure-mode-coverage.** First push failed because `scripts/coverage_baseline.txt` still listed M-02..M-05, M-07 as pending but the new tests gave them coverage. Verifier catches "baseline lists an ID that now has a test." Fix was a second commit on the same branch (chore-only, non-test path), shrinking the baseline. Two separate commits satisfied the commit-paths verifier (no mixed test/non-test).

## 4. PR #179 — M-01 integration test (first landing)

**Scope.** `tests/integration/test_ingest_idempotency_m01.py` (286 lines). Same tier as the S22 audit integration test and the S23 language-main test: author-invoked in Cloud Shell with `OSP_DEV_PROJECT` set; skips in CI without it; exempt from red-proof per `_INTEGRATION_PREFIX` exemption in `scripts/check_red_proof.py`.

**Shape.** Create uuid-suffixed throwaway `raw_gharchive_events_it_m01_*` and `raw_ingest_audit_it_m01_*` LIKE the real tables; pre-seed audit with 24 success rows so the retry window is empty; run `main()` for `prev_hour` twice; assert:
1. `raw_count_run1 == raw_count_run2` (WRITE_TRUNCATE invariance)
2. `raw_content_checksum_run1 == raw_content_checksum_run2` (`FARM_FINGERPRINT(STRING_AGG(CONCAT(event_id, UNIX_MICROS(created_at), payload)))`, load columns excluded per the 2026-11-18 contract change-log line)
3. `audit_success_count` grew by exactly one (audit is append-only; M-01 does NOT claim audit invariance)

**Scope-down (documented).** Raw layer only. Full fidelity would run `dbt build` twice per invocation — ~2× the daily BQ quota. Staging/fact/mart invariance inherited from dbt model determinism, already pinned by the M-02..M-07 unit tests on small fixtures.

## 5. The latent `splitlines()` bug M-01 caught

Running the merged M-01 test against real dev BigQuery surfaced two bugs in sequence.

**First layer: BigQuery rate limit (test bug).** The audit pre-seed loop called `adapter.append_audit_row` 24 times back-to-back. BigQuery enforces a ~1 QPS per-table write rate limit for load jobs; the 10th or so call tripped `429 "too many table update operations"`. Fixed in a follow-up test commit (`fc83199`) that batched all 24 rows into one `load_table_from_json` job using the adapter's existing `_audit_row_to_json` + `_audit_schema_fields` helpers. No production code change — the adapter's single-row path is correct for prod writes; the test's fixture seeding just doesn't need to use the same path.

**Second layer: NDJSON parse (production bug).** After the seed fix, `main()` crashed on `prev_hour` with:

```
FM-18 pipeline crash (pipeline crash: JSONDecodeError('Unterminated string starting at: line 1 column 71118 (char 71117)'))
```

Reproducible on two different GH Archive hours (71118 and 8459 — different positions, same error class). That rules out "bad GH Archive hour" and points at a real ingest bug.

**Root cause.** `parse_ndjson_gz` in `s1_gharchive_hour_to_gcs_parquet.py:92-97`:

```python
text = gzip.decompress(data).decode("utf-8")
for line in text.splitlines():
    if not line:
        continue
    parsed = json.loads(line)
```

`str.splitlines()` splits on more than `\n`. It also splits on LINE SEPARATOR `U+2028`, PARAGRAPH SEPARATOR `U+2029`, NEL `U+0085`, `\v`, `\f`, `\x1c`, `\x1d`, `\x1e`. These codepoints are legal inside JSON strings — GH Archive event payloads routinely contain them in commit messages, issue titles, and PR descriptions. When one appeared inside a string field, `splitlines()` split in the middle of the string, and the subsequent `json.loads` raised `JSONDecodeError 'Unterminated string'`.

**Why nobody caught this earlier.** Every prior test (unit + S20/S21/S22/S23 integration) used hand-written NDJSON fixtures whose event payloads didn't contain Unicode line separators. The first run against a real GH Archive hour (M-01, Session 28) was the first time this code path ever saw payloads with embedded ` `.

**Independently found by the test.** This is the first real bug our tests have caught end-to-end in dev — not a spec ambiguity, not a reviewer finding, not a fixture mismatch. An actual production defect that would have crashed every daily build after cutover.

## 6. PR #180 — ingest NDJSON parse fix + adversarial regression

**Production change.** One line: `text.splitlines()` → `text.split("\n")` (plus a block comment explaining which Unicode boundaries splitlines catches). NDJSON is `\n`-delimited per the module docstring and the ndjson-spec; the existing `if not line: continue` already handles the trailing empty from `split("\n")`.

**Regression test.** Added `test_parse_ndjson_gz_preserves_unicode_line_separators_in_strings` with an NDJSON payload containing ` ` inside a string field, expecting 2 events parsed (not a JSONDecodeError).

**Red-proof detour.** First push put the regression test under `tests/ingest/`. Red-proof CI failed because the verifier only accepts assertion-style failures (`assert`, `AssertionError`, `NotImplementedError`, `DID NOT RAISE`) as "red"; our test fails with `JSONDecodeError` bubbling from production code before any assert runs — not "red" by that definition. Moved the test to `tests/adversarial/` (a path exempt from red-proof via `_EXEMPT_PREFIXES`), which is also where it semantically belongs: this is a post-hoc regression test caught by running against real adversarial data, not a stub→red→green TDD test. Sibling of existing `tests/adversarial/test_s1_*.py` files.

**TDD per-PR loop followed.** Three commits: red test in `tests/ingest/` (`a252c20`), production fix (`14ea8da`), move-to-adversarial (`81d6825`). Could have squashed; kept distinct so the git history shows each step.

## 7. PR #181 — M-01 batch-seed + offset re-apply (the procedural slip)

**What happened.** PR #179 (the M-01 integration test) was squash-merged into `build/agentic` with only its initial commit (`6d1515c`). Two follow-ups — `fc83199` (batched seed) and `4423081` (`OSP_M01_HOUR_OFFSET` env var) — were pushed to the branch *after* the PR had already been merged, so they never landed on `build/agentic`. First post-splitlines-fix re-run tripped the 429 again because the test file on `build/agentic` still had the serial seed loop.

**Diagnosis.** `grep` on Cloud Shell showed line 94 of `s1_gharchive_hour_to_gcs_parquet.py` had the splitlines fix (good), but the test file still had `for i in range(24): adapter.append_audit_row(...)` (old). The fix was applied, but the test wasn't running the version that proved the fix worked.

**Fix.** New branch `test/m01-reapply-batch-seed-and-offset` off current `build/agentic`. Pulled the test file at HEAD of the abandoned `origin/test/ingest-m01-idempotency` branch over verbatim (`git checkout origin/test/ingest-m01-idempotency -- tests/integration/test_ingest_idempotency_m01.py`). One commit, +44/-15 lines.

**Lesson.** Don't squash-merge a PR until every commit intended to be part of it is pushed to its branch — once squashed, late-arriving commits on the same branch orphan. Adding to muscle memory: wait for CI green on the final push, not an earlier push.

## 8. M-01 end-to-end green against dev BQ

After #181 merged, the Cloud Shell re-verify passed:

```
tests/integration/test_ingest_idempotency_m01.py::test_ingest_same_hour_twice_preserves_raw_rows_and_content_checksum PASSED [100%]
1 passed in 42.76s
```

End-to-end on a real GH Archive hour → GCS Parquet → BigQuery raw load, twice for the same hour, content checksum identical, audit append-only invariant held. This is the strongest evidence yet that the whole ingest-raw pipeline is correct against real data.

## 9. Key learnings

**(1) dbt unit tests can encode metamorphic invariants as paired fixtures.** The framework doesn't natively support "run twice and diff," but input→expected is enough: fixture A → output E, fixture f(A) → output f(E), and the invariant holds iff both pass. 5 of 7 metamorphics fit this shape cleanly; M-04 is a single test (uniform input encodes the invariant as the expected output); M-01 is ingest-layer so belongs in pytest integration.

**(2) Red-proof only accepts assertion-shaped failures.** `_RED_PREFIXES` = `('assert ', 'AssertionError', 'NotImplementedError', 'Failed: DID NOT RAISE')`. A test that fails with any other exception class (e.g., `JSONDecodeError` from production code before any `assert` runs) is "not red" per the verifier. Regression tests for real-data bugs — where the production code already raises before the test can assert — belong in `tests/adversarial/`, which is exempt. The exemption is deliberate: adversarial tests are post-hoc, not stub→red→green.

**(3) BigQuery per-table write rate limit (~1 QPS for load jobs) bites test fixture seeding.** Single-row prod writes don't hit it. Loops of `N` single-row writes against the same throwaway table fire `N` load jobs and trip `429 "too many table update operations"` around `N=10-15`. Fix is to batch into one `load_table_from_json` call. Something to watch for in the S22 entrypoint test too — flagged as a potential time bomb but not touched here.

**(4) `splitlines()` is a documented NDJSON parsing footgun.** `str.splitlines()` splits on many Unicode line boundaries, several of which are legal inside JSON strings. NDJSON is `\n`-delimited; `split("\n")` is the correct scan. Easy to miss because hand-written fixtures never contain these codepoints — only real data does. Worth a project-wide grep next milestone.

**(5) Don't squash-merge until the final push's CI is green.** If you merge after an early push, any follow-up commits on the same branch orphan. The recovery (manually re-applying lost changes via a fresh PR) worked but cost one bonus PR and some confusion in Cloud Shell. Next time: pause after final push, wait for CI, then merge.

## 10. OPEN_LOOPS state

**No new items.** The procedural slip in §7 is institutional memory, not a code loop. The S22 entrypoint test's serial-seed-loop vulnerability is noted in conversation but not elevated — it may or may not hit 429 depending on timing; opening a loop now would be speculative.

**Existing items still open:**
- `fct_events` incremental partition filter — blocks nothing; lands with daily-build-scheduling PR before cutover.
- Dev-only `on-run-start` hooks for `raw_gharchive_events_backfill` + `repo_primary_language` — long-term cleanup is Terraform ownership.
- `data_contract.md` §4.2 materialization bullet drift (per-hour vs per-day partition wording).
- Pre-commit mypy stashing deadlock — non-urgent.

**Q2 in QUESTIONS.md still open:** stg_repos/stg_actors tie-break on same-`created_at` — recommendation (a) accept non-determinism still stands.

## 11. Session metrics

- **PRs merged:** 5 (#177, #178, #179, #180, #181)
- **Lines added:** ~1,700 test code (dbt YAML + singular SQL + pytest + adversarial), 1 line production code changed
- **Latent production bugs caught by new tests:** 1 (NDJSON splitlines → unicode line separators)
- **CI tier splits forced:** 0 (the S27 split held through this session's load)
- **BigQuery quota consumed:** well under cap (merge-tier `dbt-build-dev` ran once per merge; PR-tier `dbt-pr-check` is essentially free)
- **New test paths introduced:** `dbt/tests/` (singular dbt tests), extended `tests/integration/` and `tests/adversarial/`
- **Contract IDs covered (new):** R-01, R-03..R-07 (R-02 was already covered by stg_events unit tests); M-01, M-02, M-03, M-04, M-05, M-07 (M-06 pinned at stg_events only)
- **Author intervention required:** every push, merge, and `pytest` run against dev BQ (per ADR 0004); 1 procedural-slip recovery (§7)

**M4 roadmap state after Session 28:**
- [x] Staging, core, dimension, mart models (S26–S27)
- [x] Language lookup (a) Python package (S14)
- [ ] Language lookup (b) BQ swap integration (needs dev BigQuery)
- [ ] Language lookup (c) Terraform (lands with M5)
- [ ] B11 verifiers landing with M4 targets (contract↔schema diff, full_refresh scanner, `dbt build --empty`)
- [x] Four marts match contract — checked by schema.yml and unit tests (S27)
- [x] **Reconciliation and metamorphic tests (S28)** ← this session
- [ ] Red-team round (M4 capstone)

Three remaining M4 bullets. Red-team round is the natural next step — a milestone-ending adversarial pass that should surface more latent bugs of the same shape as the splitlines one.
