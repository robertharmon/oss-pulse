# M4 red-team round — plan

> The attack plan for M4's end-of-milestone adversarial round, per
> `docs/ways_of_working.md` §4. M4 covers the dbt layer: staging →
> fact → dimensions → four marts, plus seven reconciliation counts
> (R-01…R-07) and seven metamorphic relations (M-01…M-07). The round
> runs at the end of M4 once dbt builds green against dev BigQuery,
> and its findings feed back into the M4 close-out before
> `m4-done` tags the branch.
>
> **Scope of this document:** which attempts to try, in what order,
> against which FM-nn / R-nn / M-nn / contract clause. It does NOT
> write the tests themselves. Each attempt that lands during the round
> becomes one test under `tests/adversarial/`, per the shape of the
> existing `test_s1_*.py` files.
>
> **Stop rule** (`docs/ways_of_working.md` §4): round ends after 3
> logged attempts in a row fail to break anything.
>
> **Difference from the final round plan** (`docs/final_red_team_plan.md`):
> that one targets inter-stage boundaries at the end of the build.
> This one targets dbt's **internal** correctness — the staging rules,
> fact grain, mart math, and the R-nn / M-nn tests themselves. Some
> overlap at boundary 3 (ingest ↔ dbt) is deliberate; the final round
> hits that boundary from the ingest side, this round hits it from
> dbt's.

---

## 1. What this round is targeting

M4 lands twelve dbt tests specified in the contract:

- **Reconciliation** (§5.8): R-01…R-07, dbt singular tests tagged by
  ID. Each counts rows in two places and asserts equality over "the
  build's window" (contract §1).
- **Metamorphic** (§5.9): M-01…M-07, pairs of fixture builds that
  change input in a known way and compare outputs.

The round tries to break each of these — AND the staging / mart
transformations they rely on. Twelve entries isn't enough because a
clever attack can defeat the test without actually breaking the mart.
E.g., R-05's "sum of total_prs_opened_90d = count of is_pr_opened" can
be satisfied by a staging bug that double-counts on both sides.

So each attempt targets **both** a test (R-nn or M-nn) **and** the
specific code path it exercises. The failure mode this exposes gets
logged with a stable ID.

## 2. Attempts

Each entry: **target** (R-nn / M-nn / FM-nn / contract clause),
**input shape** (what the hand-crafted fixture looks like),
**expected handling** (what dbt should do), **break signal** (what
would show us a regression).

### 2.1 Staging transformations

**Attempt 1a — Suppression-then-dedup ordering (FM-10).**
Craft two raw rows with the same `event_id` in the same hour, where
the first row's `actor_id` is on `actor_suppressions.csv` and the
second row's is not. The §4.2 rule order is "suppressed → out of
range → duplicate," so the suppressed row is dropped first. Expected:
the non-suppressed row survives in `stg_events`. **Break if:** both
rows are dropped (the dedupe partition saw the suppressed row as the
"first" one for that `event_id` and dropped the second as a duplicate).

**Attempt 1b — out-of-range-then-dedup ordering (FM-11).**
Same shape as 1a: two rows, same `event_id`, same hour; first row has
`created_at = '2014-12-31'` (outside the window), second is in range.
Expected: first dropped as out-of-range, second kept. **Break if:**
second dropped as duplicate of first.

**Attempt 1c — a row from a failed ingest attempt leaks through.**
`raw_gharchive_events` has rows with `ingest_run_id = A` (outcome
`failed`, FM-14) and `ingest_run_id = B` (outcome `success`) for the
same hour. Staging's join to `raw_ingest_audit` should only pull
attempt B's rows. **Break if:** attempt A's rows appear in
`stg_events` (would show up as R-01 failing: lines_read ≠
staging-rows-for-that-hour, since A's rows aren't accounted in B's
`lines_read`).

**Attempt 1d — unknown `event_type` lands in raw (FM-07).**
Insert a row with `event_type = 'FutureAwesomeEvent'`. Expected:
staging's `accepted_values` test warns with tag `alert`; the dbt
build logs ERROR for warned alert-tagged tests; the row flows through
(doesn't crash marts). **Break if:** the warn fires silently (no
ERROR log) or the row is dropped from staging.

### 2.2 `stg_events` → `fct_events` (R-03)

**Attempt 2a — `payload_action` extraction with a null payload.**
A raw row whose `payload` is literally `null` (not `{}`). `stg_events`
must still produce a row (`payload_action = NULL`). Fact reads
`payload_action` instead of `payload` per §4.2. Expected: R-03 holds
(staging rows = fact rows, regardless of null payloads). **Break if:**
fact drops the row (a JOIN against the parsed action excluded it) or
`payload_action` extraction crashes.

**Attempt 2b — Unicode `event_id` edge.**
GH Archive is generally ASCII in IDs, but let's prove it: a row with
`event_id = "42-🦀-01"`. The BigQuery `STRING` type handles it; the
dbt staging/fact models must too. **Break if:** R-03 fails because
the group-by on `event_id` loses the row, OR a sqlfluff rule chokes
during compilation.

### 2.3 Marts — `mart_trending_repos` (R-04, M-07)

**Attempt 3a — Repo renamed within the window.**
Same `repo_id`, different `repo_name` on the first and last hour of
the window. Contract §5.3 says the mart shows the **latest**
`repo_name`. Expected: mart has one row with the newer name. R-04
holds (counts don't depend on name). **Break if:** two rows
(one per name) appear.

**Attempt 3b — Repo with zero activity in the window.**
A `repo_id` that's in `dim_repos` but had zero events in the trailing
7 days. Contract §5.3 says only repos with activity are in the mart.
Expected: the repo is NOT in `mart_trending_repos`. **Break if:** a
row with all zeros appears (left-join-from-dim-repos bug).

**Attempt 3c — M-07 (one-repo-only change).**
Metamorphic: build fixtures A and B where B = A + a handful of new
events for one `repo_id`. Expected: only that repo's row in
`mart_trending_repos` differs; every other row is identical (same
rank or shifted by exactly one when the test repo gained the top
slot). **Break if:** other repos' delta measures change — would
indicate the mart's date-range filter or window function is leaking
across repos.

### 2.4 Marts — `mart_language_share` (§5.4, §5.7)

**Attempt 4a — Contributor active across two languages.**
One `actor_id` opens a PR to a Python repo AND to a Rust repo in the
same month. The mart counts "unique contributors touching each
language"; §5.4's contract says the actor is counted in both.
Expected: the actor shows up in both languages' totals for that
month. **Break if:** deduplication across languages drops them from
one (`COUNT(DISTINCT actor_id) GROUP BY language` done wrong).

**Attempt 4b — `dim_repos.primary_language` is NULL for a repo (§5.7).**
A repo with activity but no row in `repo_primary_language` (or a row
with `primary_language = NULL`, `not_found = TRUE`). §5.4 says it
rolls up under `(unknown)`. Expected: the row shows up in the
`(unknown)` series. **Break if:** the repo is dropped from the mart
entirely (inner join bug) or rolled into a wrong language (coalesce
bug).

**Attempt 4c — M-03 (actor relabel; shares unchanged).**
Run the pipeline twice; in the second run apply a one-to-one mapping
of every `actor_id` to a different value. Expected: `share_pct` is
unchanged per `(month, language)`; the exact actor identities don't
matter. **Break if:** any share changes — would indicate the mart is
counting identities in a way the §5.9 M-03 contract forbids.

### 2.5 Marts — `mart_contributor_concentration` (R-05, M-04, M-05)

**Attempt 5a — Perfectly balanced repo (M-04).**
A repo where every PR opener opens the same number of PRs. Gini must
be 0. **Break if:** gini comes back non-zero (numerical precision
issue in the Gini SQL, division-by-zero handling).

**Attempt 5b — Scaled-up activity (M-05).**
Multiply every PR opener's open count on one repo by the same factor
(e.g., 3×). Gini is scale-invariant. Expected: unchanged.
**Break if:** gini changes — likely a bug where the metric depends on
absolute counts rather than the distribution shape.

**Attempt 5c — Single-contributor repo.**
Repo with exactly one PR opener who opened 50 PRs. Gini should be 0
(one data point, no inequality to measure). **Break if:** gini
returns NaN or 1 (Lorenz-curve edge case).

### 2.6 Marts — `mart_time_of_day_activity` (R-06)

**Attempt 6a — Hour-of-day truncation at UTC midnight.**
Events at `23:59:59` and `00:00:01` of adjacent days should fall into
hours 23 and 00, respectively. Expected: the bucket counts are
correct. **Break if:** both events fall into hour 23 (a `DATE_TRUNC`
on local time instead of UTC) or both into hour 00 (off-by-one in
`EXTRACT(HOUR …)`).

**Attempt 6b — Languages with identical hourly distributions.**
Two languages whose repos fire the same hourly pattern. §5.6's
`pct_of_language_30d` sums to 100 per `(language, bucket)`. Expected:
R-06's second clause holds for both. **Break if:** one of the two
hits 99.99 or 100.01 due to floating-point drift (should be fine at
BQ precision, but worth pinning).

### 2.7 R-07 — the state coverage test

**Attempt 7a — An hour with 3 attempts total but zero of trigger
`schedule`.**
Three `replay` attempts, all failed. R-07 lumps "any trigger" into
the "given up" count. Expected: the hour is classified "given up"
and the test passes. **Break if:** the test only counts `schedule`
failures — would let an all-replay-failed hour be classified
"pending" forever.

**Attempt 7b — A 3-hour-old hour with 2 attempts.**
Right at the "younger than 3 hours" boundary. Expected: classified
"pending." **Break if:** the test uses `<` where it should use `<=`
(or vice versa) at the 3-hour boundary.

### 2.8 Build-window semantics (§1)

**Attempt 8a — Replay of hour 23 of day D after day D's build (FM-17).**
A late hour lands via replay after dbt already built day D. Expected:
§1 says the next daily build rebuilds day D; on that next build the
replay's rows appear in the marts. **Break if:** the mart still shows
the pre-replay counts after the next build (day-selection bug: using
"newest ingest since last build" instead of "any hour with a newer
success than the build timestamp").

**Attempt 8b — An hour never ingested at all.**
An hour in the window that has zero `raw_ingest_audit` rows (its
scheduled run never fired; the hour-loop retry hasn't gotten to it
yet). Expected: R-07 classifies it "pending" (if < 3 hours old) or
fails (if older). The marts for the hour's day reflect the hours we
do have. **Break if:** the mart silently renders with a missing hour
treated as zero events (should surface via R-07 or R-02).

## 3. Order of attempts

Attempts land one-at-a-time in a round PR, in rough order of likelihood
to find something.

1. **2.1 staging transformations first.** The §4.2 rule-ordering is
   fresh code at M4 time, and the suppress-vs-dedup interaction (1a)
   is the kind of corner that's easy to get wrong.
2. **2.3-2.6 mart-specific attempts.** Each mart has one or two
   attempts that force a specific SQL shape (Gini edges, hour-of-day
   boundary, repo rename). Fastest to write once fixtures exist.
3. **2.7 R-07.** The state-coverage test is itself under test here —
   does it correctly flag "silently missing" hours.
4. **2.8 build-window semantics.** Needs a two-run pipeline test, so
   more setup; save for later in the round.
5. **2.2 fact-layer.** Thin layer; unlikely to find much.
6. **Overlap with final round:** attempt 8a (FM-17) also appears in
   `final_red_team_plan.md` §2.3 attempt 3a. Land it once, in whichever
   round reaches it first; cross-link.

## 4. Expected outcome

- **Likely finds 1-3 real bugs.** M3's round found 1 in 7 attempts
  against a single stage. M4 covers more SQL surface area and
  introduces metamorphic tests for the first time; the base rate
  probably goes up.
- **Likely surfaces 1-2 contract ambiguities** — something like the
  unknown-language rollup rule (§5.7: "primary_language from the
  cache, otherwise `(unknown)`") when `repo_primary_language` has a
  row with `primary_language = NULL` but `not_found = FALSE`. Does
  that count as "in the cache" or "not in the cache"? Expect the
  round to make this explicit.
- **If the round finds >4 bugs:** stop and treat it as a signal that
  the mart SQL needs a design review before M4 closes.

## 5. What is deliberately NOT in this round

- **The dbt-side of the inter-stage boundary** (ingest → raw table →
  staging). The final round (`final_red_team_plan.md` §2.3) owns
  these.
- **Freshness-SLA violations.** §4.1 says 2h freshness; §6.2 says 28h
  dashboard freshness. These are operational, not test-against-
  fixtures-able.
- **BigQuery slot contention / quota limits.** Operational at prod
  scale, not fixture-reproducible.
- **Language-cache concurrency** — the ADR 0006 CREATE OR REPLACE
  swap mechanic. ADR 0006 already specifies the atomicity;
  demonstrating under contention needs a live-BQ race which is M7's
  round, not M4's.

## 6. Baseline burn-down

`scripts/coverage_baseline.txt` currently (2026-12-09) has 11 dbt-side
IDs untested: `FM-07`, `FM-11`, `FM-15`, `FM-19`, `FM-20`, `R-01`
through `R-07` (seven), `M-02` through `M-07` (six — M-01 already has
a test via s1's adversarial round for same-hour ingestion). Actually
counting the file: 7 R-IDs + 5 M-IDs listed + 4 FM-IDs = 16 (also
FM-02, FM-16, FM-17, FM-18 from the ingest side, plus FM-20 from
dashboard).

Target by end of M4 round: every R-nn and M-nn targeted above gets a
test; baseline shrinks by ~10 entries. The remaining FM-nn's are
split across M7 (FM-20 dashboard, FM-02 late-hour) and already-planted
final-round coverage.

## 7. Cross-references

- `docs/ways_of_working.md` §4 — definition of a red-team round.
- `docs/data_contract.md` §4.2 — staging rule ordering.
- `docs/data_contract.md` §4.6 — pipeline failure modes (FM-13 to
  FM-20); FM-15, FM-17, FM-19 live here.
- `docs/data_contract.md` §5.3-§5.6 — the four marts.
- `docs/data_contract.md` §5.8 — R-01…R-07.
- `docs/data_contract.md` §5.9 — M-01…M-07.
- `docs/final_red_team_plan.md` — the whole-pipeline round at M7;
  overlaps with this round at §2.3 (ingest ↔ dbt).
- `tests/adversarial/` — home for one test per attempt.
- `scripts/coverage_baseline.txt` — the shrink-only list this round
  burns down for the dbt-side IDs.
