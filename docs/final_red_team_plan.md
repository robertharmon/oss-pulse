# Final red-team round — plan

> The attack plan for M7's end-of-build adversarial round, per
> `docs/ways_of_working.md` §4. Unlike the per-milestone rounds (which
> each target one stage), this round targets the **whole pipeline
> together** and the **inter-stage boundaries** where coverage has
> historically been thin. The round itself runs after M7 code-complete
> and before the `build/agentic → main` rebase-merge.
>
> **Scope of this document:** which attempts to try, in what order,
> against which failure-mode or contract clause. It does NOT write the
> tests themselves — those get authored during the round, each as a
> single test under `tests/adversarial/` pointing at a stable FM-nn,
> R-nn, M-nn or clause ID, following the shape of the existing
> `test_s1_*.py` files.
>
> **Stop rule** (`docs/ways_of_working.md` §4): round ends after 3
> logged attempts in a row fail to break anything.

---

## 1. What makes this round different

The three prior rounds hit one stage at a time:

- **M3 round** (Session 11, PR #79): seven attempts against `s1` in
  isolation. Found FM-06's nested-null gap.
- **M4 round:** not yet run (gated on dbt + dev BQ).
- **M5-M6 rounds:** none — infrastructure-only milestones.

The final round's premise is that stages pass their own tests but still
compose badly. Six places the composition could break:

1. **s1 ↔ s2 handoff.** s1 says "success" but s2 can't load the file.
2. **s2 ↔ raw_ingest_audit.** The row shape the chain assembles vs. the
   row BQ accepts.
3. **Ingest ↔ dbt.** The partitioned raw table vs. dbt's incremental
   predicate.
4. **dbt ↔ marts.** A mart query shape vs. the view underneath it.
5. **Dashboard ↔ marts.** A missing / stale mart partition vs. the
   dashboard's `as_of_date` logic.
6. **Alerting path.** A real Cloud Monitoring alert payload vs. the
   router's transformer.

The attempts below are organized by boundary, not by stage.

## 2. Attempts

Each entry: **target** (FM-nn / R-nn / M-nn / contract clause), **input
shape** (what the hand-crafted fixture looks like), **expected handling**
(what the pipeline should do), **break signal** (what would show us a
regression).

### 2.1 Boundary 1 — s1 ↔ s2 handoff

**Attempt 1a — s2 would delete the partition on arrival (FM-13).**
Craft an `IngestResult` with `expected_hour` 4 days in the past (older
than the 3-day partition expiration) and `outcome="success"`. Feed it
to the chain + s2 layer. Expected: s2 refuses pre-flight, chain assembles
`outcome="failed"`, `failure_mode="FM-13"`, `rows_loaded=None`,
`bq_load_job_id=None`. **Break if:** the load call fires anyway (the fake's
call counter in s2's test file is the canonical assertion); the audit row
reports `success`; or `rows_loaded`/`bq_load_job_id` aren't `None`.

**Attempt 1b — reconciliation mismatch after load (FM-14).**
s1 reports `parquet_rows=12345`; s2's fake returns
`LoadJobOutcome(rows_loaded=12300)`. Chain assembles the audit row.
Expected: `outcome="failed"`, `failure_mode="FM-14"`, BUT
`bq_load_job_id` and `rows_loaded` ARE populated (the load happened).
**Break if:** these fields come back `None` (reported like FM-13, losing
the signal that the load actually ran).

**Attempt 1c — s2 success path without an s1 success.**
Impossible in theory (the chain orchestrator only calls s2 after s1
success), but let's prove it at the type/chain level: construct an
`s1_result` with `outcome="failed"` and an `s2_result` with
`outcome="success"`. Feed to `merge_s1_s2`. Expected: `merge_s1_s2`
returns `s1_result` unchanged — the success-on-failure impossibility
is silently handled. **Break if:** merge returns something with
`outcome="success"` (an s2 call that shouldn't have happened poisoning
the audit row).

### 2.2 Boundary 2 — s2 ↔ raw_ingest_audit row

**Attempt 2a — error_message contains BigQuery credentials.**
Stage an s2 failure whose `error_message` contains what looks like a
service-account key or OAuth token (fake values, obviously). Chain
builds the audit row. Audit table's `error_message` column caps at
1,000 chars (contract §4.5). Expected: the row load handles the long
string without panic and (more importantly) the error message does not
leak credentials into logs or into the audit column verbatim. **Break
if:** the audit row loads a verbatim secret, OR the log line emitted by
`log_outcome` contains the secret unredacted.
*Note:* this is a credential-handling test, not an availability test.
If `log_outcome` doesn't currently redact, this round discovers that.

**Attempt 2b — `attempt_number` overflow.**
Craft 1,000 prior audit rows for one hour (99 schedule failures, 1
success, 900 more failures). Call `compute_attempt_number(..., trigger="schedule")`.
Expected: returns a bounded integer (900+). **Break if:** a sort that
assumed <= 3 attempts crashes, or the return type is somehow non-int.

### 2.3 Boundary 3 — ingest ↔ dbt

Both of these are **M4 round carryovers** — they need dbt + dev BQ to
run, so they land in the round itself, not before. Listed here so the
plan is complete.

**Attempt 3a — dbt incremental skips a late partition (FM-17).**
Script: ingest hour 23 of day D after dbt's daily build already ran.
Expected: next daily build's day selection (contract §1) picks up day D
and rebuilds. **Break if:** the mart's row count for day D doesn't
change after the second build.

**Attempt 3b — raw ∪ backfill-twin view with duplicate hours.**
Backfill writes to `raw_gharchive_events_backfill`; a later re-ingest
hits `raw_gharchive_events`. The staging view's `UNION` could double-
count. Contract §4.2 says staging dedups on `event_id` — prove it.
Expected: `R-02` (duplicate count) passes with duplicates preserved
through raw and absorbed by staging. **Break if:** the mart's count
jumps proportional to the backfill-twin's row count.

### 2.4 Boundary 4 — dbt ↔ marts

**Attempt 4a — `mart_trending_repos` with a deleted repo.**
A repo with WOW activity that deleted its public GitHub page between
day D-1 and day D. The `repo_id` is stable; `repo_name` may lag renames.
Expected: contract §5.3 promises the latest `repo_name` seen at `as_of`.
**Break if:** the mart shows an old name that the dashboard then links
to a dead URL.

**Attempt 4b — `mart_language_share` and an org that renamed its
primary language mid-month.**
Language lookup refreshes weekly (ADR 0006); a mid-week rename lands in
the next weekly build. Contract §5.4 says `(unknown)` while a cache row
is missing / stale. Expected: the share % for the new language ramps
across the next two months as the cache catches up. **Break if:** the
share jumps instantly (indicates the staging layer joined on a live
query to GitHub API instead of the cached `dim_repos.primary_language`).

### 2.5 Boundary 5 — dashboard ↔ marts

**Attempt 5a — snapshot mart has no row for yesterday's `as_of_date`.**
Drop the `as_of_date=yesterday` partition from `mart_trending_repos`.
Dashboard asks for yesterday per `_latest_snapshot_date()`. Expected:
contract §3 fallback — "fall back once to the day before." **Break if:**
the chart shows empty, OR the dashboard raises an exception (the
missing-mart handling shipped in #110 catches load errors, but an empty
DataFrame is different — that's "load succeeded, 0 rows").

**Attempt 5b — dashboard renders during a `TRUNCATE` in progress.**
Timing attack: dashboard query hits the mart mid-rebuild. BigQuery's
snapshot isolation should prevent partial reads. Expected: either the
old data or the new data, never a mix. **Break if:** the dashboard's
row count for a mart differs across two refreshes within one dbt build
window (snapshot-isolation leak).

**Attempt 5c — `OSP_DASHBOARD_MODE=live` with a missing SA key secret.**
Streamlit app boots without the `[gcp_service_account]` TOML block.
Expected: the import of `pandas_gbq` or the first `read_gbq` call
raises; the dashboard shows the `_render_section` warning for every
chart. **Break if:** Streamlit shows a stack trace OR renders a chart
with empty data silently.

### 2.6 Boundary 6 — alerting path

**Attempt 6a — Cloud Monitoring sends a payload with a missing
`incident.policy_name`.**
Real Cloud Monitoring incidents sometimes omit optional fields during
transitions. Feed the router's `reshape_for_discord` a payload with
`policy_name=None`. Expected: the Discord body has a graceful
fallback (e.g., "unknown policy"), not a `KeyError`. **Break if:** the
router crashes and the alert is lost.

**Attempt 6b — Discord webhook returns 429 (rate limited).**
Fire 100 alerts in a burst (Cloud Monitoring can flap). Expected: the
router honors `Retry-After`, OR drops with an `ERROR` log Cloud
Monitoring then re-delivers. **Break if:** the router retries
synchronously and times out the function, leaving Cloud Monitoring
with no completion signal.
*Scope:* needs the real webhook; land during cutover with a test channel.

**Attempt 6c — kill-switch fires alongside an alert in flight.**
Simulate budget-breach Pub/Sub message landing while the router is
mid-flight on an unrelated alert. Expected: kill switch unlinks billing;
the in-flight router invocation completes naturally (Cloud Function
stays alive until its invocation ends). **Break if:** the router
crashes mid-flight on billing-unlink (would indicate a hidden BQ /
Secret Manager read on each invocation).

## 3. Order of attempts

Attempts land one-at-a-time in a round PR, in rough order of likelihood
to find something. Author-callable rough priority:

1. **2.1 (s1↔s2) first** — three attempts targeting the newest interface
   boundary. Most recent code, most likely to have gaps.
2. **2.5 (dashboard↔marts)** — user-facing; silent failures here are
   the worst kind.
3. **2.2 (audit-row shape)** — credential-handling attempt (2a) is high
   stakes and quick to write.
4. **2.6 (alerting)** — 6a is pre-cutover-writable; 6b/6c land during
   the cutover smoke tests.
5. **2.3 (ingest↔dbt), 2.4 (dbt↔marts)** — need dev/prod BQ; land during
   the cutover smoke stage.

## 4. Expected outcome

- **Likely finds 0-2 real bugs.** Prior-round base rate (M3 round found
  1 bug: FM-06 nested-null in 7 attempts). This round covers
  multi-stage composition which hasn't been hammered yet — so maybe
  slightly higher.
- **Likely surfaces one latent spec ambiguity** — something like
  attempt 5a's empty-DataFrame vs missing-mart distinction, which the
  current fallback only partially handles.
- **If the round finds >3 bugs:** stop and treat it as a signal that
  integration testing coverage is thinner than estimated, before
  cutting over.

## 5. What is deliberately NOT in this round

- **Multi-day backfill correctness end-to-end** — already covered by
  the backfill-twin design (contract §4.1) and dbt's day-selection
  tests when they exist.
- **Secret Manager + KMS key rotation** — security §3 handles rotation
  as an operational task, not a pipeline failure mode.
- **GitHub Archive going fully offline for > 24h** — pipeline degrades
  to "no new data" gracefully (the hour-loop retry is bounded by the
  24-hour window); not a code failure, nothing to test.
- **Streamlit Community Cloud's own outages** — downstream consumer; no
  engineering control.

## 6. Update to coverage_baseline.txt

When the round lands, each attempt that becomes a test lets its
`FM-nn` / `R-nn` / `M-nn` ID come off `scripts/coverage_baseline.txt`.
Round-closing PR removes those IDs. Target: baseline at zero (per
roadmap §1.1 point 4) by the end of the round or the cutover smoke.

Currently (2026-12-08): 21 IDs on the baseline. Round attempts above
target 10 distinct IDs (FM-13, FM-14, FM-10, FM-17, FM-02, R-02, FM-06,
FM-16, FM-07, FM-20); the rest of the 21 are M4 reconciliation /
metamorphic / M-nn IDs that need dbt + dev BQ regardless and come off
during that phase.

## 7. Cross-references

- `docs/ways_of_working.md` §4 — definition of a red-team round.
- `docs/data_contract.md` §3.3, §4.5, §4.6 — the failure-mode IDs.
- `docs/data_contract.md` §5.8, §5.9 — reconciliation and metamorphic IDs.
- `tests/adversarial/` — the home for one test per attempt.
- `scripts/coverage_baseline.txt` — the shrink-only list this round
  burns down.
- `scripts/check_red_proof.py` — explicitly exempts `tests/adversarial/`
  (PR #80 amendment): adversarial tests are post-hoc regressions, not
  pre-impl specs.
