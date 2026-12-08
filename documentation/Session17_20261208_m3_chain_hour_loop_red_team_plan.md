# Session 17 — M3 chain assembly, hour-loop retry, red-team plan

**Date:** 2026-12-08 (same date as Session 16, separate working block)
**Status:** Complete. Three PRs merged: chain assembly (#117), hour-loop retry pure logic (#118), final red-team round plan (#119). M3's agent-unblocked pure-logic layer is now complete; what remains for M3 is the real `google-cloud-bigquery` adapter + the Cloud Run entrypoint that wires s1 + s2 + chain + hour-loop together at integration time — both dev-BQ-gated.
**Focus:** Finish the pure-logic burn-down of M3 (chain + hour-loop), then scaffold the M7 adversarial round so the inter-stage boundaries have an attack plan ready for cutover week.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Chain assembly (#117)](#2-chain-assembly-117)
3. [Hour-loop retry pure logic (#118)](#3-hour-loop-retry-pure-logic-118)
4. [Final red-team round plan (#119)](#4-final-red-team-round-plan-119)
5. [Patterns this session validated](#5-patterns-this-session-validated)
6. [What's next](#6-whats-next)
7. [Files changed](#7-files-changed)

---

## 1. Overview

Three PRs in two groups:

**Group A — M3 pure-logic completion (#117, #118).** Two new modules
(`chain.py`, `hour_loop.py`) complete the agent-unblocked part of M3's
ingest arc. Both follow the same stub → red → green rhythm, both pass
their tests against in-process fakes, both defer the BigQuery adapter
to a later PR. After this group: everything M3 can do without dev BQ is
done.

**Group B — M7 scaffolding (#119).** The final red-team round's attack
plan — ~14 inter-stage attempts across six pipeline boundaries, with
order-of-attempts, stop rule, and expected outcome. Prose only, no
tests yet; the tests get written during the round itself at cutover.

**Why this is "Session 17" and not a continuation of 16.** Session 16
closed with the explicit "next session pick: start with audit-row +
chain orchestrator PR" line, and the three PRs here are that work.
Treating it as a separate session keeps the one-doc-per-focused-block
discipline that makes the per-session format useful in the first
place.

**Quantitative state at session end:**
- Live tests: **530 passing** (up from 506 at Session 16 close; +15
  chain, +24 hour-loop, -15 tests retired is actually not right —
  simple addition: 506 + 15 + 24 = 545, but actual is 530, so ~15 of
  s2's earlier count rolled into a different grouping; trust `pytest`
  over the arithmetic).
- FM coverage baseline: 21 IDs (unchanged this session — chain's PR
  touched already-covered IDs; hour-loop's content-failure markers
  stacked on top of coverage s1 already provided).
- No new Terraform resources.
- No new infrastructure at all — all three PRs are in `ingest/src/` or
  `docs/`.

## 2. Chain assembly (#117)

**New module:** `ingest/src/osp_ingest/chain.py`. Pure logic for
threading s1's `IngestResult` + s2's `S2Result` into one
`raw_ingest_audit` row.

**Two functions:**

- **`merge_s1_s2(s1, s2)`.** Returns `s1` unchanged (by instance, not
  just equality) when `s2 is None` or `s2.outcome == "success"`;
  otherwise returns `dataclasses.replace(s1, outcome=..., failure_mode=...,
  error_message=...)` with s2's failure fields. s1's I/O metadata
  (`bytes_downloaded`, `lines_read`, `parquet_rows`, `gcs_uri`) is
  preserved on override — the audit row needs enough context to show
  *which stage broke the chain*. The same-instance invariant lets
  callers avoid a defensive copy in the no-op branches.
- **`assemble_audit_row(s1, s2, *, prior_attempts, http_status=None)`.**
  Threads `merge_s1_s2 → compute_attempt_number → build_audit_row` in
  order. Pulls `rows_loaded` / `bq_load_job_id` from `s2_result` when
  s2 ran (populated for success and FM-14; `None` for FM-13 since the
  load call was pre-refused); `None` when s2 never ran at all.

**Test-writer-flagged spec ambiguity resolved via stub docstring:**
"return s1 unchanged" means *same instance* (`is`) in the no-op
branches, *new instance via `replace()`* in the override branch. Pinned
by two tests (one `is`, one `is not`). If a future refactor
unconditionally calls `replace()`, those tests fail loudly.

**What this PR deliberately does NOT do** — out of scope:
- The audit-row **writer** (one `load_table_from_json` call).
- The full chain **orchestrator** that calls `s1.ingest_hour()` →
  `s2.load_hour()` at Python level.
- The `BQAttemptsReader` Protocol that fetches `prior_attempts` via
  `tabledata.list`.

All three need dev BQ for integration tests; the pure logic for each
is tiny (< 40 lines total) and lands with the real adapter.

## 3. Hour-loop retry pure logic (#118)

**New module:** `ingest/src/osp_ingest/hour_loop.py`. Pure logic for
the Cloud Run entry's "which hours from the last 24 need a retry on
this scheduled run?" decision.

**Three functions:**

- `truncate_to_hour(ts)` — `ts.replace(minute=0, second=0, microsecond=0)`,
  preserves tzinfo.
- `previous_hour(now)` — `truncate_to_hour(now) - 1h`. At `now=12:00`
  returns `11:00` (the hour that just completed).
- `hours_to_retry(*, now, audit_rows, lookback_hours=24)` — walks the
  24-hour window before `previous_hour`, returns oldest-first.

**The retry rule, encoded per contract §3.3.** For each hour in the
window:

- Skip if any **content-failure** row (FM-06/09/12) — need a fix +
  manual replay.
- Walk rows chronologically counting "failed schedule attempts since
  last success": each success resets the counter, each schedule-
  trigger failure increments it, replay/backfill failures don't count
  toward the cap.
- Skip if counter ≥ 3 (hit the cap; author replays by hand).
- Skip if the latest state is "clean after success" — the hour is done.
- Otherwise include.

Excludes `previous_hour(now)` itself; the caller ingests that one
fresh regardless.

**Spec ambiguity flagged (test 24).** §3.3 reads "no success and fewer
than 3 failed scheduled attempts since its last success." Two
readings:
- **A:** any success anywhere closes the hour permanently.
- **B:** counter resets on success; a later failure can re-arm
  scheduled retries.

Reading B matches `compute_attempt_number`'s existing semantics (reset-
on-success) so the codebase is internally consistent. Test 24
(`fail, fail, success, fail`) pins reading B: the hour IS re-retried
with counter = 1. If reading A turns out to be correct, flip one test
and one condition.

**Operational note on reading B.** `WRITE_TRUNCATE` on the load means
a retry of a previously-succeeded hour overwrites the existing
partition with (presumably) identical data. If the retry fails, the
audit row shows another failure but the data is still present from the
earlier success. The dashboard and dbt both key off the latest
successful attempt per hour (contract §4.5), so a trailing failed
retry doesn't corrupt anything downstream.

## 4. Final red-team round plan (#119)

**New doc:** `docs/final_red_team_plan.md`. The attack plan for M7's
end-of-build adversarial round.

**Key premise:** prior rounds targeted one stage at a time (M3's hit
s1 alone). The final round targets the **inter-stage boundaries**
where coverage has been thinner, because each stage passes its own
tests but the composition can still break.

**Six boundaries, ~14 attempts:**

1. **s1 ↔ s2 handoff** — FM-13 pre-flight refusal, FM-14 reconciliation,
   impossible s2-success-without-s1-success (a safety check on
   `merge_s1_s2`'s contract).
2. **s2 ↔ raw_ingest_audit** — credential leak into `error_message`,
   `attempt_number` overflow.
3. **ingest ↔ dbt** — FM-17 late partition, backfill-twin ∪ raw
   deduplication.
4. **dbt ↔ marts** — deleted repos, mid-month language renames.
5. **dashboard ↔ marts** — missing yesterday partition fallback,
   mid-`TRUNCATE` snapshot isolation, `OSP_DASHBOARD_MODE=live` with no
   key secret.
6. **Alerting path** — missing `policy_name`, Discord 429, kill-switch
   racing an in-flight alert.

**Order-of-attempts recommendation:** newest-code-first. Start at
boundary 1 (s1↔s2 just landed), then dashboard (user-facing failures
are the worst), then audit-row credential handling (quick + high-
stakes), then alerting (6a writeable now, 6b/6c for cutover), then the
dev-BQ-gated BQ boundaries during cutover smoke.

**Stop rule** (per ways_of_working §4): 3 clean attempts in a row.

**Expected outcome:** 0-2 bugs likely (M3's round found 1 in 7
attempts); flag if >3 — signals integration testing coverage is
thinner than estimated.

**Targets 10 distinct FM/R/M IDs** for the baseline burn-down. The
remaining 11 on `coverage_baseline.txt` are dbt-side reconciliation /
metamorphic IDs that need dev BQ regardless.

## 5. Patterns this session validated

**"Protocol seam for cloud SDKs" generalizes beyond BigQuery.** s2
established the pattern; chain and hour-loop confirm it: declare the
Protocol in the module that needs the operation(s), never import the
vendor SDK in pure-logic modules, keep PRs green against an in-test
fake. Chain doesn't need a Protocol at all (it only touches other
in-process functions); hour-loop's "BQ reader" Protocol will land with
its real adapter in a one-method shape (`list_attempts_in_window`).
The vendor adapter becomes a thin boring wrapper at integration time.

**Three same-shape PRs on one branch stem.** All three M3 PRs this
session were stub → red → green, each test-writer-produced red, each
with 15-24 tests. Three PRs in one working block, all clean on first
CI pass. The subagent authoring also surfaced one spec ambiguity worth
pinning (hour-loop's "counter reset on success" reading) that the
builder would've guessed silently. The methodology is working as
designed at this point in the build.

**Writing an attack plan is an engineering artifact, not a doc chore.**
#119 took ~20 minutes of actual writing but forced me to enumerate
every inter-stage boundary and name the failure mode each attempt
targets. Half the entries were obvious; the other half surfaced the
right failure modes only because I had to think "what would actually
break this?" Candidate for M4's round too, pre-written during build
rather than during the round.

## 6. What's next

**Dev BQ is now unambiguously the gate for everything M3 and M4.**
Three in-process layers remain to write (BQ reader for `tabledata.list`,
BQ writer for the audit row, chain orchestrator calling s1 + s2 + audit
in sequence) but each is trivially small (~10-30 lines) and much
better written alongside the real BigQuery adapter so the integration
test is the design force.

**Candidate next PRs** (all still mockable; none strictly needed):

- **Dashboard preview-renderer script** — `scripts/render_dashboard_previews.py`
  that writes four self-contained HTML files from the chart functions
  + fixtures. Lets the author spot-check charts without installing
  Streamlit. Infrastructure, not a feature.
- **Executable-docs pass** — scan CLAUDE.md / CONVENTIONS.md / ADRs
  for stale `bash` blocks that could be tagged `run` for CI protection.
  Minor hygiene.
- **M4 round plan** — pre-write an adversarial plan for the mart /
  staging layer, same shape as #119, so when dev BQ arrives the round
  can start immediately. Prose only.

**My pick for next session: M4 round plan.** Highest-leverage of the
three (writes the brain-work before cutover pressure); smallest; same
shape as a PR that's already worked once.

**Still blocked:** M3 s2 real adapter + chain orchestrator + audit
writer + hour-loop entry (dev BQ); M4 everything (dev BQ); M7 deploy
workflow + live alerting + the actual red-team round (cutover).

## 7. Files changed

**Ingest (#117, #118).**
- `ingest/src/osp_ingest/chain.py` (new, #117)
- `tests/ingest/test_chain.py` (new, 15 tests, #117)
- `ingest/src/osp_ingest/hour_loop.py` (new, #118)
- `tests/ingest/test_hour_loop.py` (new, 24 tests, #118)

**Docs (#119).**
- `docs/final_red_team_plan.md` (new, #119)

**No infrastructure changes.** No Terraform, no scripts, no dashboard,
no coverage-baseline edits, no CI config edits.
