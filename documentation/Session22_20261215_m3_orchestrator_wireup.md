# Session 22 — M3 Orchestrator Wire-Up (`run_once` + `__main__`)

**Date:** 2026-12-15
**Status:** Complete
**Focus:** Two PRs closed M3's orchestrator wire-up: `run_once` (hour-loop retry + s1 → s2 → audit chain, pure-logic layer) in **#148**, and `__main__` (Cloud Run jobs entrypoint — env-var surface, real-client adapters, exit code) in **#149**. One meaningful spec decision caught at review: FM-18 (pipeline crash) attempts write **no** audit row, matching `data_contract.md` §4.6 against an initial impl that synthesized one.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [PR #148 — `run_once` orchestrator](#3-pr-148--run_once-orchestrator)
4. [Decision — FM-18 writes no audit row](#4-decision--fm-18-writes-no-audit-row)
5. [PR #149 — `__main__` entrypoint](#5-pr-149--__main__-entrypoint)
6. [What Got Unblocked](#6-what-got-unblocked)
7. [Files Changed](#7-files-changed)

---

## 1. Overview

Session 21 proved the audit adapter against real dev BigQuery; all the Protocol seams s1 / s2 / audit depend on were in place. This session consumed those seams into a running orchestrator and a Cloud Run jobs entrypoint, built behind the full ways-of-working `§3.1` per-PR loop (stubs → red → green → reviewer round).

- **#148** — `ingest/src/osp_ingest/run_once.py`. Pure-logic orchestrator: fetch audit priors per candidate hour, decide the retry set via `hour_loop.hours_to_retry`, then for each ordered hour run s1 → optional s2 → `assemble_audit_row` → `append_audit_row` → `log_outcome`. Dependency-injected via `IngestFn` / `LoadFn` Protocols + `AuditBQClient`.
- **#149** — `ingest/src/osp_ingest/__main__.py`. Reads env vars (`OSP_PROJECT_ID`, `OSP_ENV` required; FQN/bucket overrides optional with `DECISIONS §4` defaults), opens a `bigquery.Client` in a `with` block, builds adapter closures over `s1.ingest_hour` / `s2.load_hour` / `BigQueryAdapter`, calls `run_once`, returns an exit code that reflects the previous hour's outcome only.

Headline: **M3's orchestrator wire-up is code-complete.** Only the dev-BQ integration test for `main()` (PR 3) is outstanding before the M3 `s1+s2` and `raw_ingest_audit` bullets flip from `[~]` to `[x]`.

## 2. Motivation and Context

### Why this cohort came next

Session 21's audit adapter was the last Protocol implementation M3 needed. With s1 (**Session 11**), s2 (**Session 16**), `raw_ingest_audit` pure logic (**Session 12**), `hour_loop` + `chain` (**Session 17**), and the `BigQueryAdapter`'s two Protocols (**Sessions 20 and 21**) all landed, the only missing piece was an orchestrator that *composed* them into "one scheduled run."

### Scope split: pure logic vs. real clients

The orchestrator has two distinct responsibilities: deciding what to do (which hours, in what order, isolate per-hour failures how), and wiring real GCP clients to the Protocols. These separate cleanly along a seam that keeps the first fully unit-testable with hand-rolled fakes and defers the second to the integration-test layer. PR 1 ships the first; PR 2 ships the second; PR 3 (next session) will ship the dev-BQ integration test — matching the S20/S21 code-then-integration split.

### Why five commits on PR 1

PR 1 landed in three commits by plan (stubs → red → green) then added two more after the reviewer round surfaced a real spec divergence (§4). The per-PR loop in `docs/ways_of_working.md` §3.1 step 5 — "when a test is wrong, the builder asks, test-writer re-derives, then builder re-impls" — handled this case cleanly: one `AskUserQuestion` to the author, one test-writer re-run (tests-only commit), one impl fix (non-test commit). Commits stayed path-isolated throughout.

## 3. PR #148 — `run_once` orchestrator

Five commits on `feat/ingest-run-once-orchestrator`:

- **`cb096d7`** — stubs: new `ingest/src/osp_ingest/run_once.py` with `RunConfig` / `RunReport` / `HourOutcome` dataclasses, `IngestFn` / `LoadFn` Protocols, `run_once` raising `NotImplementedError`.
- **`51069a1`** — red tests: `tests/ingest/test_run_once.py`, 13 tests covering report shape, retry-set composition and order, s2-skipped-on-s1-non-success, `attempt_number` via `compute_attempt_number`, WARNING/WARNING/ERROR log routing on 1st/2nd/3rd availability failures (RUNBOOK §3.2), per-hour exception isolation, append-exception isolation, config labels/FQN plumbing, per-hour `fetch_prior_attempts` calls.
- **`7d03961`** — first green: all 13 pass. Implementation at this point *synthesized* an FM-18 audit row on caught exceptions — see §4.
- **`38eea3b`** — test-writer rewrite of the exception-isolation test to match `data_contract.md` §4.6 (tests-only commit).
- **`578e433`** — impl fix: on caught exception, no audit row is written; also retargeted three stale spec cross-references from "RUNBOOK §3.4 — pipeline crash" (which is actually "Secret leaked") to "`data_contract.md` §4.6".

### Shape of `run_once`

```python
def run_once(
    *,
    now: datetime,
    config: RunConfig,
    ingest_fn: IngestFn,
    load_fn: LoadFn,
    audit_client: AuditBQClient,
) -> RunReport:
    # 1. Validate config.
    # 2. candidate_hours = [prev_hour - lookback_hours ... prev_hour).
    # 3. For each candidate + prev_hour: audit_client.fetch_prior_attempts(event_hour=h).
    # 4. retry_hours = hours_to_retry(now, all_window_priors, lookback_hours).
    # 5. For each ordered hour (retries first, then prev_hour):
    #       _attempt_hour → HourOutcome.
    # 6. Return RunReport(started_at, finished_at, previous_hour, hours).
```

Per-hour work is in `_attempt_hour`, which catches s1 / s2 / assemble crashes and `append_audit_row` crashes separately; see §4 for the FM-18 clause.

### Fetch pattern

The orchestrator calls `fetch_prior_attempts` once per candidate hour plus once for the previous hour. That's 25 `tabledata.list` calls per scheduled run under the default `lookback_hours=24`. All free (`tabledata.list` is billed free per `data_contract.md` §4.5) and the audit table is tiny by design (`tables.tf` comment: ~730 rows/month). Keeps `AuditBQClient` narrow — a window-scan method would optimize N → 1 calls for no measurable gain at this scale.

### Deferred nit

Reviewer flagged that the window priors fetch runs *outside* `_attempt_hour`'s try; one `fetch_prior_attempts` exception would abort the whole run, breaking per-hour isolation. Low probability (free call on a tiny table) and documented in the PR body for a follow-up. Not blocking.

## 4. Decision — FM-18 writes no audit row

### What was found

The first green impl synthesized a `failure_mode="FM-18"` `AuditRow` on caught exceptions and appended it to `raw_ingest_audit`. The pre-merge reviewer subagent flagged this as a direct spec contradiction:

- `data_contract.md` §4.6, FM-18 row: *"Cloud Run logs the crash; the attempt leaves no audit row. … The hour has no success, so the next run retries it (§3.3 rule)."*
- `data_contract.md` §3.3, retry cap: three failed **scheduled attempts since the last success** stop auto-retries.

Writing a synthetic `schedule`-triggered failed row for each caught exception would make `hours_to_retry` count the crashes toward the 3-strike cap. After three successive exceptions on the same hour, the hour would be *dropped from the retry set* — contrary to §4.6's intent that FM-18 retries indefinitely until success or human intervention.

### The decision

Robert chose the as-written reading: **no audit row is written on a caught exception**. The log line still identifies FM-18 (via `_log.error` with structured `extra={"failure_mode": "FM-18", ...}`), but nothing is appended. The next scheduled run's `fetch_prior_attempts` sees no row for the hour, `hours_to_retry` owes it again, and the loop proceeds.

### What changed

```python
# Before (7d03961):
except Exception as exc:
    audit_row = _fm18_audit_row(...)        # synthesize failed row
    # … fall through to append audit_row

# After (578e433):
except Exception as exc:
    exc_msg = f"pipeline crash: {exc!r}"
    _log.error(
        "ingest failed: FM-18 pipeline crash (%s)", exc_msg,
        extra={"failure_mode": "FM-18", ...},
    )
    # audit_row stays None; the `if audit_row is not None:` guard below
    # skips the append.
```

The `HourOutcome` dataclass carries `audit_row: AuditRow | None`; downstream consumers (`exit_code_for_report` in PR 2) check both the None case and the `outcome` field.

### Why this matters

Three successive genuine crashes on the same hour are more likely from an infrastructure cause (BigQuery outage, Cloud Run out-of-memory, SIGTERM at the 15-minute boundary) than a code bug. Keeping the hour on the retry queue indefinitely *is* the right behavior for a transient outage — the next scheduled run will try again, and eventually succeed or produce a different (recorded) failure mode. Stopping after three would turn a transient blip into a lost hour.

The alternative explored but rejected: add a new `FM-21` (or similar) that §3.3 explicitly exempts from the retry cap, and write that row. Rejected because it needs a contract amendment + an ADR and preserves nothing meaningful — the Cloud Run crash log is already captured in Cloud Logging, which is where FM-18 debugging actually happens.

## 5. PR #149 — `__main__` entrypoint

Four commits on `feat/ingest-main-entrypoint`:

- **`0fb7769`** — stubs: `ingest/src/osp_ingest/__main__.py` with `EnvConfig` dataclass, `MissingEnvVarError` / `InvalidEnvVarError`, `parse_env` / `build_run_config` / `exit_code_for_report` / `main` all raising `NotImplementedError`.
- **`1f55095`** — red tests: `tests/ingest/test_main_entrypoint.py`, 14 tests (17 items after parametrization) across the three pure helpers.
- **`e535fed`** — green: 17/17 pass.
- **`9ce3e4e`** — reviewer-nit fixes (§5.3).

### Env-var surface

First env-var surface defined in the repo; `terraform/cloud_run_jobs.tf` leaves the container `env` block to `--source` deploys.

- **Required:**
  - `OSP_PROJECT_ID` — BigQuery project (dev or prod).
  - `OSP_ENV` — `dev` or `prod`. Feeds the `env` label (`cost_model.md` §10) and FQN derivation.
- **Optional (defaults per `DECISIONS.md` §4):**
  - `OSP_RAW_BUCKET` — defaults to `osp-raw-events-<env>`.
  - `OSP_RAW_TABLE_FQN` — defaults to `<project>.osp_raw_<env>.raw_gharchive_events`.
  - `OSP_AUDIT_TABLE_FQN` — defaults to `<project>.osp_raw_<env>.raw_ingest_audit`.

Overrides exist so the (not-yet-written) integration test can target throwaway tables without interleaving with a real scheduled run's audit history. Deliberately NOT added: `OSP_LOOKBACK_HOURS` — a scheduled run always wants the contract-§3.3 default of 24.

### Exit-code rule

```python
def exit_code_for_report(report: RunReport) -> int:
    last = report.hours[-1]      # always the previous_hour
    if last.audit_row is not None and last.audit_row.outcome == "success":
        return 0
    return 1
```

Only the previous hour gates the exit code — the "did I do my hourly job" signal. Retry-hour failures are *not* exit-code failures because they're already owed again on the next scheduled run per `data_contract.md` §3.3. FM-18 (audit_row=None) is a non-success and exits 1.

### Reviewer nits (fixed in `9ce3e4e`)

Two nits caught before merge:

1. **`load_fn` ignored the injected `now`.** The initial `main()` passed `datetime.now(UTC)` into `load_hour` directly — defeating the `main(now=...)` injection seam that the PR 3 integration test will use to pin FM-13 timing. Fix: thread `at` (the injected or default `now`) through to `load_hour(now=at)`.
2. **`RunConfig.labels` docstring was stale.** It claimed labels are "forwarded by `load_fn` to the raw load job", but `load_hour` doesn't accept a `labels` kwarg — s2's raw load carries only its per-attempt `{"component": ingest_run_id}`. Fixed the docstring in `run_once.py`; added an **OPEN_LOOPS** entry to track growing `load_hour`'s label surface so `cost_model.md` §10 attribution works end-to-end on the raw load job too.

### Resource management

- `bigquery.Client` opened in a `with` block (`DECISIONS §7`).
- `storage.Client` constructed bare — it does not implement the context-manager protocol (OPEN_LOOPS 2026-12-14). Documented in `main()`'s docstring.

### Deployment command (not in this PR)

Buildpacks will typically pick up `__main__.py` and run `python -m osp_ingest`. The first `gcloud run jobs deploy --source` will confirm or require an explicit `command` in `terraform/cloud_run_jobs.tf`. Surfaced in the PR body; author will see it at deploy time.

## 6. What Got Unblocked

**M3 orchestrator wire-up is code-complete.** The two `[~]` M3 roadmap bullets — `s1+s2` and `raw_ingest_audit` — need only the dev-BQ integration test to flip to `[x]`. That's PR 3's job and belongs in a follow-up session.

**The Protocol-first seam has been applied three times now:** S20 (s2's `BQClient`), S21 (`AuditBQClient`), and this session (`IngestFn` / `LoadFn` in `run_once`). Each adds ~50 lines of adapter code and gets its own fake-driven unit-test suite. M4 language-lookup sub-item (b) will be the fourth.

**Session 17's `chain.assemble_audit_row` and `hour_loop.hours_to_retry` are now called from running code**, not only from unit tests. Their public contracts held — no surprises during integration.

**One new OPEN_LOOPS entry** this session: widen `s2.load_hour`'s signature to accept run-level labels so `cost_model.md` §10 attribution works for the raw load job. Complements the existing 2026-12-14 note about `storage.Client`'s context-manager shape.

## 7. Files Changed

### Created
| File | Purpose |
|---|---|
| `ingest/src/osp_ingest/run_once.py` | Pure-logic orchestrator (#148). |
| `ingest/src/osp_ingest/__main__.py` | Cloud Run jobs entrypoint (#149). |
| `tests/ingest/test_run_once.py` | 13 unit tests for the orchestrator (#148). |
| `tests/ingest/test_main_entrypoint.py` | 14 unit tests (17 items) for the entrypoint pure helpers (#149). |

### Modified
| File | Change |
|---|---|
| `ingest/src/osp_ingest/run_once.py` | `RunConfig.labels` docstring corrected post-review (#149, `9ce3e4e`). |
| `OPEN_LOOPS.md` | New entry: grow `s2.load_hour` to accept run-level labels (#149). |

### Not touched
No Terraform, no data contract, no architecture doc, no cost model, no access matrix, no ADR — everything this session needed was already in place. The contract-§4.6 FM-18 decision (§4) is a *re-read* of existing spec, not an amendment.
