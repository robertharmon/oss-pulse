# Session 20 — s2 BQ Adapter Cohort: Adapter, Tables, Payload Fix, Integration Test

**Date:** 2026-12-14
**Status:** Complete
**Focus:** Landed the four-PR dev-BQ cohort that proves M3 s2 end-to-end against real dev BigQuery. The `BigQueryAdapter` concrete implementation ships behind the `BQClient` Protocol, the raw-layer tables (`raw_gharchive_events`, `raw_ingest_audit`) are now Terraform-managed, a design mismatch in the `payload` column type was caught and fixed, and the integration test that caught it now guards the adapter against regression — all exercised green against the live dev project.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [PR #140 — BigQueryAdapter](#3-pr-140--bigqueryadapter)
4. [PR #141 — Terraform raw-layer tables](#4-pr-141--terraform-raw-layer-tables)
5. [PR #142 — payload JSON → STRING fix](#5-pr-142--payload-json--string-fix)
6. [PR #143 — s2 integration test + red-proof exemption](#6-pr-143--s2-integration-test--red-proof-exemption)
7. [What Got Unblocked](#7-what-got-unblocked)
8. [Files Changed](#8-files-changed)

---

## 1. Overview

Session 19 cleared the ADR 0008 dev-side chokepoint: dev BigQuery datasets `osp_raw_dev` / `osp_staging_dev` / `osp_analytics_dev` went live. This session built the first dev-BQ-dependent work on top of that foundation, following the pre-written M3 plan.

Four PRs merged in order:

- **#140** — `BigQueryAdapter` class implementing the `BQClient` Protocol declared in Session 16's s2 pure-logic PR (#115). Three-commit test-first loop: stubs → 12 red tests → green.
- **#141** — Terraform for `raw_gharchive_events` (prod + dev) and `raw_ingest_audit` (prod + dev). First `google_bigquery_table` resources in the module.
- **#142** — Fixed a design mismatch caught by the integration test: s1's Parquet writes `payload` as `pa.string()`, but Terraform declared the BigQuery column as `JSON`. BigQuery refuses STRING→JSON on Parquet loads, so the physical type was changed to STRING; `JSON_VALUE` accepts STRING arguments, so dbt's `payload_action` extraction is a one-line prose change in the contract, not a logic change.
- **#143** — One integration test under a new `tests/integration/` directory that loads a 3-row synthetic Parquet into the live dev table and reads it back. Required a red-proof carve-out mirroring the existing `tests/adversarial/` exemption — author-approved in session.

Headline: **the BigQueryAdapter is proven end-to-end against real dev BigQuery.** `1 passed in 10.14s` on the integration run.

## 2. Motivation and Context

### Why this cohort came next

Session 19 ended with a long "unblocked" list: M3 s2 I/O wire-up, M3 `raw_ingest_audit` BQ writer, M4 language-lookup sub-item (b), D2. The author explicitly opted for s2 I/O wire-up on the grounds that it finishes the M3 ingest story end-to-end, while the other three all branch into their own PR chains.

### The seam that was already in place

PR #115 (Session 16) had already landed s2's pure logic behind a `BQClient` Protocol. Nothing in `s2_gharchive_gcs_parquet_to_bq_raw.py` depends on `google-cloud-bigquery` — only on the Protocol. Unit tests have been using a hand-rolled fake since then. This session's job was to write the one real implementation.

### The test-first discipline question

Thin SDK adapters tempt a "skip the test-first loop, it's just wiring" argument. Decided against: argument-translation bugs (wrong partition-decorator syntax, wrong `write_disposition`, labels dropped) are exactly the kind of subtle mistake fake-SDK unit tests catch cheaply. Cost of the ceremony is small; consistency with s1/s2/audit is worth more than 30 saved minutes.

## 3. PR #140 — BigQueryAdapter

Three commits following ways_of_working.md §3.1:

- **Stubs commit (`700d5ed`).** `ingest/src/osp_ingest/bq_adapter.py` declares `BigQueryAdapter(client: bigquery.Client)` with both methods raising `NotImplementedError`. `ingest/pyproject.toml` gains `google-cloud-bigquery>=3.25,<4.0`. `uv lock` regenerated.
- **Red commit (`ac23cea`).** Test-writer subagent added 12 tests in `tests/ingest/test_bq_adapter.py` using hand-rolled `@dataclass` fakes (no `unittest.mock`) — fake `Client` with `get_table` and `load_table_from_uri`, fake `Table` with `time_partitioning`, fake `LoadJob` with `job_id` / `output_rows` / `result()`. All 12 fail with `NotImplementedError` against the stubs.
- **Green commit.** `get_partition_expiration_ms` reads `table.time_partitioning.expiration_ms` with two `None` guards (returns `None` for both no-time-partitioning and no-expiration-ms cases); `load_parquet_from_gcs` builds a `LoadJobConfig(source_format=PARQUET, write_disposition=WRITE_TRUNCATE, labels=...)`, destination is `f"{table_fqn}{partition_date}"`, blocks on `job.result()` so a load failure raises (DECISIONS §6).

**mypy-strict friction:** first green attempt returned `table.time_partitioning.expiration_ms` directly — mypy flagged "returning Any from function declared to return `int | None`". Fixed with an explicit `int()` cast after a `None` guard. One-line adjustment, no behavioral change.

**12 tests — categories covered:**
- Partition-expiration reads (×4): normal case, `time_partitioning is None` (backfill twin), `expiration_ms is None`, `get_table` called with the right FQN.
- Load wiring (×8): source URI pass-through, destination `fqn + partition_date`, `source_format = PARQUET`, `write_disposition = WRITE_TRUNCATE`, `labels` pass-through (`component` label per cost_model §10), `job_id` surfaced on outcome, `output_rows` surfaced (FM-14), `job.result()` called (fail-fast per DECISIONS §6).

## 4. PR #141 — Terraform raw-layer tables

Four `google_bigquery_table` resources in a new `terraform/tables.tf`:

- `raw_gharchive_events` prod + dev — hourly time-unit partition on `created_at`, 259,200,000 ms (3 days) expiration, clustered on `repo_id`, 14-column schema from data_contract §4.1. Prod `deletion_protection = true`; dev off (routinely rebuilt).
- `raw_ingest_audit` prod + dev — no partitioning, no clustering (tiny, kept), 16-column schema from §4.5.

**Not declared:** `raw_gharchive_events_backfill`. ADR 0003 §3 has ingest create it on first `trigger=backfill` and the author drop it once every backfilled day is built and balanced. Dynamic lifecycle → not IaC.

**Per ways_of_working §3.3:** Terraform is config/scaffolding — no test-first loop. CI gates (`terraform-fmt`, `terraform-validate`) carried it. The planted-plan drill was skipped by author discretion (CI validate covered the HCL; dev is reversible).

**First concrete `google_bigquery_table` resources in the module.** Schema defined inline per table rather than as external JSON files — single `jsonencode([...])` block each, reads cleanly next to the partitioning / clustering / labels declarations.

### Applied against dev

One `terraform apply -target=...` in Cloud Shell created the two dev tables (`2 to add, 0 to change, 0 to destroy`). Verified with `bq ls osp_raw_dev` — labels, partition expiration and cluster key all intact.

## 5. PR #142 — payload JSON → STRING fix

### How this bug surfaced

While preparing the s2 integration test (PR #143), the first real load run against dev threw:

```
google.api_core.exceptions.BadRequest: 400 Provided Schema does not match
Table oss-pulse-dev-2026:osp_raw_dev.raw_gharchive_events$2026121421.
Field payload has changed type from JSON to STRING
```

### Root cause

Two assumptions didn't line up:

- **s1's `RAW_SCHEMA` (Session 11):** declares `payload` as `pa.string()` with a docstring claiming "BigQuery's Parquet loader accepts STRING into a JSON destination column." The claim was never tested end-to-end — pyarrow has no first-class JSON dtype, and s1's unit tests never loaded the Parquet into real BigQuery.
- **Terraform (PR #141):** declared `payload` as BigQuery type `JSON`, per data_contract §4.1.

BigQuery disagrees with s1's docstring assumption: STRING-Parquet into a JSON-typed column is refused.

### Options considered

1. **Change `payload` to STRING in Terraform + contract.** Simplest. `JSON_VALUE(payload, '$.key')` accepts STRING arguments, so dbt's `stg_events.payload_action` extraction wording changes but the SQL function stays the same. Portfolio value of the BQ `JSON` type on `payload` is small for this project (one `JSON_VALUE` call either way).
2. **Keep JSON, emit Parquet's JSON logical-type annotation from pyarrow.** Preserves the type. Cost: pyarrow 18 doesn't natively emit the JSON logical type; requires an Arrow extension type or post-hoc Parquet metadata rewrite. Nontrivial yak-shaving, blocks M3.
3. **Stage through STRING then atomic swap with PARSE_JSON.** Extra billing and complexity for marginal gain.

**Picked (1).** The author approved after I presented the three-way framing per ways_of_working §5.

### Scope of the fix

- `terraform/tables.tf` — `payload` type `JSON` → `STRING` in both prod and dev tables.
- `docs/data_contract.md` §4.1 — payload row's type column, with a rationale note explaining the pyarrow-no-JSON-dtype + BQ-strict-type-match reality.
- `docs/data_contract.md` §4.2 — `payload_action` extraction wording now explicitly calls `JSON_VALUE(payload, '$.action')`.
- `docs/architecture.md` §3 — component responsibility table row.
- `docs/cost_model.md` §2.3, §5.1 — two prose references.
- Change log entries on data_contract.md and architecture.md.

Applied in Cloud Shell as a destroy-and-recreate of the dev table (BigQuery doesn't support in-place column-type changes; the dev table had zero rows so safe). Prod hasn't been applied yet, so no prod impact.

## 6. PR #143 — s2 integration test + red-proof exemption

### The test

`tests/integration/test_bq_adapter.py` — one test gated on `OSP_DEV_PROJECT`. Builds three synthetic rows in `RAW_SCHEMA`, writes a Zstandard Parquet to `BytesIO`, uploads to `gs://osp-raw-events-dev/integration-tests/<uuid>.parquet`, calls `BigQueryAdapter.load_parquet_from_gcs` against the live dev table, asserts `rows_loaded == 3` and a non-empty `bq_load_job_id`, queries the partition back and asserts `COUNT(*) == 3`. Cleanup in a nested `finally`: `DELETE` the partition rows and `blob.delete()`.

Runs manually in Cloud Shell under ADR 0004:

```
OSP_DEV_PROJECT=oss-pulse-dev-2026 uv run pytest \
  tests/integration/test_bq_adapter.py -v
# 1 passed in 10.14s
```

### Three bugs caught along the way

Three defects surfaced while writing this test — one in my own assumption, one in s1's docstring, one in the physical schema design:

1. **`storage.Client` doesn't support `with`.** My first subagent prompt had the test wrap both `storage.Client` and `bigquery.Client` in `with` blocks. `google.cloud.storage.Client` doesn't implement the context-manager protocol (unlike `bigquery.Client`). Fixed in-branch via a test-writer follow-up. Flagged a latent s1 docstring at `s1_gharchive_hour_to_gcs_parquet.py:468` making the same claim; tracked in `OPEN_LOOPS.md` for a docs-only fix.
2. **`payload` JSON vs STRING.** PR #142 above.
3. **Red-proof check interpreted the integration test as a TDD violation.** CI's red-proof verifier (ADR 0002 §5, scripts/check_red_proof.py) expects every new test to fail red against a stubs commit. Integration tests have no stubs commit — they land after the code they test and skip in CI without an env var. From red-proof's perspective, "skip" = "not red" = violation.

### The red-proof carve-out

The existing framework already exempts `tests/adversarial/` for exactly the same reason (end-of-milestone adversarial tests land post-impl, after the red-team round). This PR extends that pattern to `tests/integration/`.

- `scripts/check_red_proof.py` — `_EXEMPT_PREFIXES = (_ADVERSARIAL_PREFIX, _INTEGRATION_PREFIX)`; `_is_proof_relevant` now checks both. `find_stubs_commit` picks up the exemption transitively.
- `docs/ways_of_working.md` §3.1 — added a note enumerating the two exempt paths with their rationale.
- `tests/scripts/test_check_red_proof.py` — three new tests mirroring the adversarial-exemption tests (integration-only-commit skipped by `find_stubs_commit`, all-integration returns None, `_is_proof_relevant` filters the new prefix).

**Author approval.** Auto-mode flagged the initial test-writer dispatch as "undermining oversight" — fair catch, since adding an exemption to a check that's currently failing on the merge-blocking PR is structurally identical to weakening the check to let the code through. Per ways_of_working §5 ("Weakening a check — ask the author"), I surfaced the exemption with options and rationale; author approved in session. Second dispatch succeeded.

### Side note on mypy

Moving the test file from `tests/ingest/test_bq_adapter_integration.py` to `tests/integration/test_bq_adapter.py` triggered a mypy module-name collision with `tests/ingest/test_bq_adapter.py`. Fixed by adding an empty `tests/integration/__init__.py` so mypy namespaces them to `integration.test_bq_adapter` vs `ingest.test_bq_adapter`. The adversarial directory doesn't have this problem because none of its test basenames collide elsewhere.

## 7. What Got Unblocked

- **M3 s2 I/O wire-up — done.** s2's pure logic + its real BigQuery adapter + an end-to-end integration test. One cohort item off the dev-BQ list.
- **M3 `raw_ingest_audit` BQ writer.** `raw_ingest_audit` now exists in `osp_raw_dev` (PR #141); the writer can follow the same adapter+integration shape proven by PRs #140 + #143.
- **M4 language-lookup sub-item (b) and D2** remain as the next candidate work items; both can proceed against the live dev datasets whenever they come up next.

## 8. Files Changed

**Code (new / changed):**
- `ingest/src/osp_ingest/bq_adapter.py` — new
- `ingest/pyproject.toml` — added `google-cloud-bigquery`
- `tests/ingest/test_bq_adapter.py` — new, 12 unit tests
- `tests/integration/test_bq_adapter.py` — new, 1 integration test
- `tests/integration/__init__.py` — new (empty, mypy namespacing)
- `tests/scripts/test_check_red_proof.py` — extended with 3 integration-exemption tests
- `scripts/check_red_proof.py` — added `_INTEGRATION_PREFIX`, `_EXEMPT_PREFIXES`
- `terraform/tables.tf` — new, 4 resources (2 tables × 2 envs)
- `uv.lock` — regenerated after the `google-cloud-bigquery` addition

**Docs / contracts:**
- `docs/data_contract.md` — §4.1 `payload` type STRING + rationale, §4.2 `payload_action` wording, change log
- `docs/architecture.md` — §3 component-responsibility row, change log
- `docs/cost_model.md` — §2.3 + §5.1 payload references
- `docs/ways_of_working.md` — §3.1 integration-exemption note
- `OPEN_LOOPS.md` — added entry for s1 docstring `storage.Client` with-claim

**PRs:** #140, #141, #142, #143. All merged to `build/agentic`.
