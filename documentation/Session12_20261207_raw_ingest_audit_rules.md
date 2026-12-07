# Session 12 — `raw_ingest_audit` Schema, Attempt Rule, Log Rule

**Date:** 2026-12-07
**Status:** Complete. One PR (#83). M3's `raw_ingest_audit` roadmap bullet is partially closed: the pure logic (schema, row builder, schedule-attempt counter, RUNBOOK §3.2 log router) is in; the BigQuery load-job wrapper and `tabledata.list` reader still wait on dev BigQuery.
**Focus:** Turn the next unchecked M3 bullet into pure, unit-testable code via the stub → red → green loop.

---

## 1. Overview

One focused PR, one new module (`ingest/src/osp_ingest/raw_ingest_audit.py`, 223 lines), one new test file (`tests/ingest/test_raw_ingest_audit.py`, 562 lines, 45 tests). Three commits per ways_of_working §3.1 (stub → red tests → green). Reviewer and spec-reconstructor subagents both green: zero blockers, zero should-fix, five nits (shipped as-is, deferred).

**What landed:**
- `AUDIT_SCHEMA` — pyarrow schema matching data_contract.md §4.5 (16 columns, REQUIRED where the contract says so, UTC-µs timestamps).
- `AuditRow` — frozen dataclass mirroring the schema, with `Trigger` / `Outcome` Literal types reused from s1.
- `build_audit_row(result, *, attempt_number, rows_loaded=None, http_status=None, bq_load_job_id=None)` — pure; copies the shared fields verbatim from `IngestResult`, `event_hour` from `result.expected_hour`.
- `compute_attempt_number(prior_attempts, *, trigger)` — pure. `schedule`: 1 + count of failed schedule attempts since the hour's last success. `replay` / `backfill`: always 1. Ignores non-schedule priors toward the schedule count. Sorts input internally.
- `log_outcome(row, logger)` — pure routing per RUNBOOK §3.2: INFO on success; WARNING on availability FM + schedule + attempt ≤ 2; ERROR on attempt 3+, on every content failure, and on any replay/backfill failure. Structured extras go on the LogRecord so the Cloud Logging alert policy can filter without parsing text.
- `AVAILABILITY_FAILURE_MODES = frozenset({"FM-01", "FM-03", "FM-04", "FM-05"})` per §3.3.

**What didn't:** the BQ load-job wrapper (writes the row via `load_table_from_json`) and the `tabledata.list` reader (fetches prior attempts for `compute_attempt_number`). Both need dev BigQuery, which is still gated on Author Setup Part 2.

## 2. Motivation and Context

Session 11 closed s1 and the M3 red-team round. The next unchecked M3 bullet in `docs/roadmap.md` is "`raw_ingest_audit` and the missing-hour rule." The BQ-coupled parts of M3 (s2, this bullet's write-path, measurement under Cloud Run) all wait on dev BigQuery, but the *rules* behind the audit table — schema shape, attempt counting, WARNING/ERROR routing — are pure and unit-testable today. That's the slice this session built.

## 3. The Per-PR Loop, Faithfully

Followed ways_of_working §3.1 end-to-end:

1. **Stub commit f504c09** — interfaces only, four functions raising `NotImplementedError`. One subtlety: `AUDIT_SCHEMA` and `AVAILABILITY_FAILURE_MODES` are module-level constants, not stub functions. Originally shipped with real values. The red-proof check (`check_red_proof.py`) requires *every* new test function to fail red against the stubs, and 19 schema/constant tests would have passed. Amended the stub commit to make both empty placeholders (`pa.schema([])` and `frozenset()`), restored in the green commit.
2. **Red commit dd097e6** — 45 tests by the test-writer subagent, touching only test paths. Three subagent round-trips: initial draft (26 fail on NotImplementedError + 19 pass on populated constants), then after the amend all 45 fail red; mypy strict needed `# type: ignore[attr-defined]` on `LogRecord` attributes attached via `extra=`; ruff format reflowed two call sites; four lint items (SIM300 yoda on a correctly-left-sided equality, two E501s, S311 on a test-only RNG) resolved with targeted `# noqa`s with in-comment reasons.
3. **Green commit 8f9169f** — populated the schema, the frozenset, and the four function bodies. 45/45 green. ruff + ruff-format + mypy strict clean.

**Verifier results locally** (all would gate the PR on CI too):
- `check_red_proof.py build/agentic HEAD` → `25 of 25 proven red`.
- `check_commit_paths.py build/agentic HEAD` → `3 commits checked` (clean).
- `check_failure_mode_coverage.py` → `33 live IDs, 11 covered, 22 on the baseline` (unchanged: this PR adds coverage for already-covered FM IDs; no new live IDs).

## 4. Subagent Review

Both ingest-tier subagents (ways_of_working §3.1 step 7) ran against the diff:

**Reviewer.** Zero blockers, zero should-fix, five nits:
1. `test_compute_attempt_number_is_order_independent` docstring says "arrive at 1"; the assertion is `expected = 2`. Stale wording.
2. `log_outcome`'s ERROR branch renders `"ingest failed: ok (...)"` when `failure_mode is None`; `"unspecified"` would read better in Cloud Logging.
3. Module docstring's "WARNING/WARNING/ERROR" shorthand is awkward next to the clearer sentence below.
4. Tie-break on identical `started_at` follows stable-sort input order; §3.3 doesn't pin it. Worth a one-line test only if we want the behavior locked.
5. `extra["hour"]` is a `datetime`; Python's Cloud Logging handler serializes to RFC 3339 so filtering works, but a pre-serialized ISO string would be marginally more portable.

Nits deferred to a follow-up at the author's discretion; PR body carries the list.

**Spec-reconstructor.** Read only the ingest code (lock hook enforces no `docs/`) and wrote the contract entry the code implies, to `build/spec_reconstruction/raw_ingest_audit_spec.md`. Columns, types, nullability, attempt-counter rule, and log-routing rule all match `docs/data_contract.md` §4.5 field-by-field. Unknowns the code alone can't pin — retention, partitioning, clustering, table/dataset name, dbt-style warehouse tests — are all contract-owned and out of this PR's scope (dbt `schema.yml` in M4, Terraform in M5).

## 5. Design Notes Worth Keeping

**Why a separate module rather than extending s1.** The audit row is a cross-cutting concern of each ingest attempt, not a pipeline stage. CONVENTIONS §1 rule 2 (specific over categorical): `raw_ingest_audit.py` names the table it serves; the `s<N>_` prefix wouldn't apply.

**Why pure logic now, BQ wrapper later.** Every behavior the roadmap bullet names is testable without BigQuery: the schema is pyarrow data; the attempt rule is a sort-and-walk over a list; the log rule is a `(trigger, failure_mode, attempt, outcome) → level` function. The BQ side is a thin adapter — construct a `[AuditRow]`, call `load_table_from_json`, read load-job statistics into `rows_loaded`. Deferring it keeps the module unit-testable and hands the BQ integration a sharp seam to meet.

**Why `extra["hour"]` is a `datetime`, not a string.** The test asserts the datetime because it's what `AuditRow.event_hour` already is; no re-serialization inside `log_outcome`. Python's Cloud Logging handler converts datetime → RFC 3339 on serialization, so `jsonPayload.hour >= "..."` filters still work. Reviewer noted this as a portability trade; left for follow-up.

**Why `compute_attempt_number` returns truthfully past 3.** The function reports the number of *this* attempt; the caller decides when to stop retrying. Splitting "what attempt is this" from "should we still be retrying" keeps each one unit-testable. §3.3 says "stops scheduled retries after the 3rd failed attempt" — that's a caller rule, not a counting rule.

## 6. What's Next

Roadmap M3 remaining:
- **`s1` + `s2` top-level bullet** — s1 is built and measured (Session 11); s2 waits on dev BigQuery.
- **`raw_ingest_audit` BQ wrapper** — writes a row via load job, reads priors via `tabledata.list`, threads `rows_loaded` from load-job statistics. Needs dev BigQuery. Follow-up PR when author setup Part 2 lands.
- **Integration into `ingest_hour`** — after the BQ wrapper, call `log_outcome` and persist the audit row at the end of each attempt. Trivial once the wrapper exists.

Everything else M3 (red-team, GE, ingest ADR) is already closed.

## 7. Files Changed

- `ingest/src/osp_ingest/raw_ingest_audit.py` (new, 223 lines)
- `tests/ingest/test_raw_ingest_audit.py` (new, 562 lines, 45 tests)
- `docs/roadmap.md` — M3 `raw_ingest_audit` bullet annotated: pure logic landed Session 12 PR #83; BQ wrapper still waits on dev BigQuery.
- `documentation/DECISION_LOG.md` — Session 12 entry under Data Ingestion.
