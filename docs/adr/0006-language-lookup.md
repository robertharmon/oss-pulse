# ADR 0006 — Primary-language lookup: separate job, cache table, polite API use

> **Status:** Accepted — sub-items (a) and (b) fully implemented
> 2026-12-07 through 2026-12-16 (S13/S23/S24/S25). Sub-item (c)
> Terraform rides with M5 at cutover.
> **Date:** 2026-12-07
> **Authors:** Robert Harmon

## Context

The four marts in [`data_contract.md`](../data_contract.md) §5 all depend
on `dim_repos.primary_language`, and GH Archive events don't carry
language. §4.2 of the roadmap approved, on 2026-11-18:

- **GitHub REST API** as the data source, with a weekly refresh.
- **`primary_language` cached in `dim_repos`**, scope = every repo that
  appears in a language-split mart (PRs, issues and stars).
- **Fallback to NULL / `(unknown)`** when the lookup can't produce an
  answer.
- **A fine-grained token with no repository permissions**, in prod
  Secret Manager `osp_github_token` ([`security.md`](../security.md)
  §3.2). Dev never uses it.
- **"Staying under GitHub's 5,000 requests/hour is designed in the M4
  ADR"** — this one.

Left open by §4.2 and `cost_model.md` §6:

1. **Where the lookup code runs.** Riding the daily dbt Scheduler job, a
   third Scheduler job (the last free one, cost model §3), or inside
   dbt via a Python model.
2. **Where the result lands and how dbt sees it,** given dbt can't call
   HTTP APIs and we don't want DML against `dim_repos` (cost model §4.4:
   DML bills, and a `MERGE` on an unpartitioned dim bills the whole
   target).
3. **The rate-limit strategy** — batching, prioritisation, what happens
   when 5,000/hr runs out mid-run or the job's task timeout is hit.
4. **FM-16's concrete spec,** which `docs/data_contract.md` §4.6 marks
   *pending* on this ADR.
5. **Dev testing** — contract §4.2 approved "recorded responses only";
   this ADR picks the file layout and the smoke-check cadence.

The decisions follow the project's cost and operating shape:
`$0/month` target with one free Scheduler slot remaining, no DML in the
daily build (cost model §4.4), fail-fast but **per repo, not
per run** (DECISIONS §6; the chart tolerates `(unknown)` slices
already).

## Decision

### 1. Separate Cloud Run job, separate Scheduler job

A third prod Cloud Run job, `osp-language-prod`, triggered by a third
Scheduler job, `osp-language-weekly`.

- **Schedule:** `0 2 * * 1` UTC (Mondays 02:00 UTC — a full week of daily
  dbt builds (seven runs at 01:30 UTC) sits between refreshes; see §8).
- **Task timeout:** 60 minutes, same as dbt.
- **Scheduler `retry_count` and Cloud Run `max-retries`: 0** (ADR 0003
  pattern; this job tracks progress in its own table so re-running from
  Scheduler would just do the same work).
- **Deploy:** `gcloud run jobs deploy osp-language-prod --source`
  (DECISIONS §10).
- **Resources:** 1 vCPU, 512 MiB (lookup is API-bound; no large
  in-memory data).

**Spends the last free Scheduler slot** (cost model §3: 3 free jobs;
after this, 2 used for ingest + dbt + this makes 3 of 3). The project
has no plans for a 4th scheduled job, so the slot would otherwise sit
idle. Nothing would be gained by riding dbt's schedule — see §Alternatives.

### 2. A cache table in `osp_analytics_<env>.repo_primary_language`

The lookup writes a dedicated cache table; dbt reads it as a source.

- **Grain:** one row per `repo_id`.
- **Columns:**
  | Column | Type | Nullable | Notes |
  |---|---|---|---|
  | `repo_id` | INT64 | No | PK. |
  | `primary_language` | STRING | Yes | GitHub's `language`. NULL ⇒ "unknown" / "not found" / "repo deleted or private". |
  | `fetched_at` | TIMESTAMP | No | When the row was last written. |
  | `http_status` | INT64 | No | Last response code (200, 404, 403, 429, 5xx). |
  | `not_found` | BOOL | No | True iff the last response was 404 (repo deleted, renamed away, or made private). |
- **Writer:** `osp-language-prod`, using **load jobs** (append-and-then-swap
  via a staging table, so each run is atomic; see §4) plus one
  `CREATE OR REPLACE` DDL per run (a query job that bills the 10 MB
  per-query minimum). Never DML.
- **Reader:** dbt, as a BigQuery source. `dim_repos` left-joins it on
  `repo_id`; `primary_language` is `coalesce(cache.primary_language, NULL)`
  — a repo without a cache row stays NULL.
- **Retention:** keep. ~85,000 events/day, maybe ~30,000 unique repos/month
  (Nov-measured); the table stays under a few MB and keeping it lets the
  "last known" fallback hold across job failures.
- **Not a dbt model**, so dbt's `full_refresh` semantics don't apply;
  the swap strategy below preserves rows the current run doesn't touch.

**Why a separate table, not `dim_repos`:**

- dbt owns `dim_repos`. Letting another writer touch it would collide at
  build time (both update `last_seen_at` etc.), and a `MERGE` from the
  lookup would bill the whole unpartitioned dim (cost model §4.4).
- A separate table lets the lookup write with free load jobs and keeps
  dbt deterministic.

### 3. Rate-limit strategy

**Budget:** 5,000 requests/hour authenticated, per token. One request =
one repo. Weekly refresh covers roughly **30,000 unique repos** at Nov
volume (an order-of-magnitude estimate from ~2,900 events/hour over 7
days with heavy repeat activity per repo; derived from cost_model.md
§2, not independently measured) to ~75,000 at Oct-high.

**At Nov volume** the whole set fits in one hour. **At Oct-high** it
needs ~15 hours of wall time at the quota ceiling, which the 60-minute
task timeout can't span. So the design has to **run gracefully short**:

1. **Priority order** (processed in this order inside one run):
   a. Repos with no cache row — new since last run.
   b. Repos with a cache row older than 14 days — stale. Empty in
      steady state (weekly cadence covers every repo in bucket (c)
      first); populates only when a previous run ran short.
   c. Repos with a cache row older than 7 days — routine refresh.
      Covers ~100% of the population at weekly cadence.
2. **Per-request pacing:** read `X-RateLimit-Remaining` and
   `X-RateLimit-Reset` from each response. When remaining is `≤ 50`,
   sleep until `Reset` + 2 seconds. This keeps the job off the secondary
   rate-limit (429) path and leaves 50 requests of headroom for
   concurrent manual calls.
3. **Secondary rate-limit (429):** exponential backoff capped at 60 s;
   after 3 consecutive 429s, exit the run cleanly (next week's run
   picks up).
4. **Task-timeout path:** when ~5 minutes of task-timeout remain, stop
   fetching, flush the staging table, swap, and log the number of repos
   still pending. The next run picks up the `fetched_at IS NULL OR
   fetched_at < now - 7d` set and continues.
5. **Repos the run never gets to** keep their last cache row (and
   therefore their last known language on the dashboard). Metamorphic
   relation M-03 still holds — relabeling actors doesn't change the
   mart; language's staleness is a separate axis.

**Repo set source:** at job start, compute a literal cutoff
`cutoff = now_utc() - 90 days` in Python; then
`SELECT DISTINCT repo_id FROM osp_analytics_<env>.fct_events WHERE
event_hour >= TIMESTAMP('<cutoff>')`. The literal cutoff keeps BigQuery's
free result cache available (cost_model §4.4 bans `CURRENT_TIMESTAMP()`
in recurring queries); it costs nothing here (the job runs weekly, so
the cache would barely help anyway), but the rule stays consistent
across the pipeline. 90 days matches the longest window any mart uses
(`mart_contributor_concentration`, contract §5.5). The query prunes
`fct_events` to its 90 daily partitions — at steady state (~2.3 GB over
400 days, Nov volume, cost_model §2) that bills ~500 MB, well under a
GiB per run.

### 4. Atomic swap, not row-level upsert

Each run:
1. Creates `osp_analytics_<env>.repo_primary_language__staging` with the
   same schema (ingest creates it on first use, like the backfill twin
   in ADR 0003).
2. Load-jobs the merged set (existing cache rows the run didn't touch
   this time + the new rows it did) into the staging table.
3. `CREATE OR REPLACE TABLE … AS SELECT * FROM __staging` (one DDL,
   10 MB minimum).
4. Deletes the staging table.

An interrupted run leaves the staging table and the previous cache
intact. The next run recreates staging from scratch.

### 5. FM-16 spec (contract §4.6)

**FM-16 — Language lookup fails or is rate-limited.** Writes its spec
per contract §1's stable-ID rule.

| Signal | Handling |
|---|---|
| **Per-repo 404** | Normal. Write the cache row with `primary_language = NULL`, `not_found = TRUE`, `http_status = 404`. Downstream groups NULL as `(unknown)`. No alert. |
| **Per-repo 403 rate-limit (primary)** | Caught by the pacing rule (§3); shouldn't fire in practice. If it does: exit the run cleanly, log `WARNING`. No alert. |
| **Per-repo 429 (secondary)** | Exponential backoff; after 3 consecutive, exit cleanly. Log `WARNING`. No alert. |
| **Per-repo 5xx** | Retry the repo up to 3 times with backoff within the run. On persistent 5xx, skip and keep the previous cache row. No alert. |
| **Token missing / invalid (Secret Manager read fails or 401 on first request)** | Exit non-zero, log `ERROR`. Alerts. |
| **Job crash (OOM, timeout past the 5-minute grace, SIGKILL)** | Cloud Run's crash log is an `ERROR`. Alerts. Next week's run picks up. |
| **All 5,000 requests used, task still has time** | Pacing (§3) should have prevented this. If seen: log `WARNING`, exit cleanly. |

**Marts never fail because of this.** A repo without a cache row
contributes to `(unknown)` slices; `mart_language_share`'s share-sum
constraint accommodates NULL as a value (contract §5.4).

### 6. Code lives under `language_lookup/`

New top-level directory alongside `ingest/`, `dbt/`, `dashboard/`,
`killswitch/`; one Python package, `uv`-managed `pyproject.toml`
(dependencies: a sync HTTP client plus `google-cloud-bigquery` and
`google-cloud-secret-manager`). Same shape as the other services. Same
deploy path as ingest and dbt: `gcloud run jobs deploy --source`
(DECISIONS §10, no Dockerfile).

Module layout, file names, and the pure-vs-adapter split are the code
PR's call, not this ADR's.

### 7. Dev testing

- **Unit tests in `tests/language_lookup/`.** Pure functions
  (`github_api.py`, `repo_cache.py`) tested exhaustively via the
  stub→red→green loop.
- **Fixtures in `tests/language_lookup/fixtures/`.** One JSON file per
  scenario: 200-with-language, 200-null-language, 404. These three are
  recorded live, unauthenticated, from stable public repos (no token
  captured). The other three — 403 primary-rate-limit, 429 secondary
  rate-limit, 5xx — **are synthetic**, constructed by hand from
  GitHub's documented response shapes (`X-RateLimit-*` headers,
  `message` body). They can't be routinely triggered against the live
  API. **No VCR library** — a JSON file per scenario is easier to
  inspect and diff than a cassette.
- **Live smoke test in CI:** one unauthenticated HEAD against
  `/repos/anthropics/claude-code` (or an equivalent stable public repo)
  per PR, with a 60/hour unauthenticated budget. Confirms the URL shape
  still works. Skippable with `OSP_SKIP_LIVE_SMOKE=1` for offline
  development.
- **No dev BigQuery dependency** for unit tests. `bq_io.py` is a thin
  adapter the unit tests mock; its integration tests wait for dev
  BigQuery (gated on author setup Part 2) and the first prod run at
  cutover, same shape as ingest's s2.

## Alternatives considered

- **Ride the daily dbt Scheduler job.** Zero Scheduler-slot spend;
  the lookup would run inside the dbt Cloud Run job as a pre-step, then
  dbt itself. Rejected because (a) it couples language freshness to dbt
  freshness — a failing lookup would stop the daily build, which runs
  marts; (b) weekly lookup + daily dbt is the approved cadence, so the
  lookup would still need its own trigger inside the container; (c) the
  free Scheduler slot is otherwise unused.

- **Update `dim_repos.primary_language` directly via MERGE.** No extra
  table, matches the mental model "dims are dims." Rejected because dbt
  owns `dim_repos` and a second writer causes build-time races, and
  because a `MERGE` on the unpartitioned dim bills the whole target per
  update (cost model §4.4). The separate cache table + dbt join is
  free.

- **dbt Python model that calls the GitHub API.** Would keep the whole
  pipeline inside dbt. Rejected because dbt-bigquery Python models run
  as BigQuery stored procedures via Dataproc Serverless, which isn't
  free, and because mixing HTTP side-effects into dbt breaks the
  "pure transformation framework" shape.

- **Enrich from a static snapshot of GitHub's language stats.** No API
  calls at all; use a monthly dump (hypothetical). Rejected because no
  such dump exists for the general repo population; the API is the only
  programmatic source.

- **Cache in GCS (JSON file), not BigQuery.** Would avoid a BigQuery
  dataset write entirely. Rejected because dbt would then read from
  GCS as an external table, which bills every scan and complicates the
  access matrix (dbt gets new GCS reads).

## Consequences

**Positive:**

- **Independence from dbt:** a lookup failure doesn't stop the daily
  build; a dbt failure doesn't block the next lookup.
- **No DML, near-zero bytes:** load jobs plus one `CREATE OR REPLACE`
  per run. Per-run cost: one `SELECT DISTINCT` over 90 partitions of
  `fct_events` (~500 MB billed at Nov steady state), one load job to
  staging (free), one `CREATE OR REPLACE` (10 MB minimum).
- **Fail-per-repo, not per-run:** one dead repo doesn't stop 29,999
  others.
- **Reusable pattern:** the same "cache table + weekly refresh" shape
  works for any future external enrichment the project might add after
  v1.

**Negative / cost:**

- **Uses the last free Scheduler slot.** A 4th scheduled job would
  cost $0.10/month. The project has no 4th job on the roadmap, but this
  closes that option without one.
- **One more identity to manage:** `osp-language-prod` SA, one
  `secretAccessor` grant on `osp_github_token`, one `dataEditor` row
  on `osp_analytics_prod`. One `run.invoker` grant on
  `run-job:osp-language-prod` for `osp-scheduler-prod`.
- **One more Artifact Registry image** (Python with an HTTP client +
  `google-cloud-bigquery` + `google-cloud-secret-manager`; probably a
  few hundred MB). Keep-2-newest cleanup policy applies, but this is
  **additive on top of** cost_model.md §6's existing $0.01–0.10/month
  overage for ingest + dbt + killswitch images. Measured at cutover;
  worst case roughly doubles the existing delta (so $0.02–0.20/month
  total).
- **Language on new repos is stale until the next Monday.** A repo
  appearing in Tuesday's events shows as `(unknown)` for up to 6 days.
  Acceptable: the charts aggregate over 7-day/30-day/90-day windows,
  and NULL is a legitimate category.

**Neutral but worth noting:**

- **At Oct-high volumes the job runs short.** This is designed in,
  not a failure mode. The dashboard's `(unknown)` slice grows
  proportionally; the fix is to raise the token's rate limit (upgrade
  to a GitHub app), which is out of v1 scope.
- **Dev has no Secret Manager** (access matrix §3), so dev tests cannot
  use the token. The recorded-fixtures + unauth smoke-test design is
  the one approved in contract §4.2.

## Follow-ups to apply after approval

Not part of this ADR's PR; each lands in its own PR when the code
arrives in M4:

- **`docs/data_contract.md`:**
  - §4.6 FM-16: replace *pending* with the §5 spec above.
  - §5.7: tighten from "options A/B" to "option A, through the
    `repo_primary_language` cache table; Option B (NULL) is the
    per-repo fallback, not a project-wide choice." Document the cache
    table's columns.
- **`docs/access_matrix.md`:**
  - §2: add `osp-language-prod` principal.
  - §4.2: add four rows — `secretAccessor` on `osp_github_token`,
    `dataEditor` on `osp_analytics_prod` (or scoped at
    table-level if tighter), `jobUser` at project level, and
    `run.invoker` for `osp-scheduler-prod` on
    `run-job:osp-language-prod`.
  - §5: "who can touch X" view updated.
- **`docs/cost_model.md`:**
  - §3 Cloud Scheduler row: "3 of 3" (used to be 2 of 3).
  - §6 add the lookup's expected use (API-bound, ~1 vCPU-minute per
    1,000 repos, trivial Cloud Run usage).
  - §4.3 monthly query total: add a tiny line for the lookup's
    weekly `SELECT DISTINCT` and `CREATE OR REPLACE`.
- **`docs/architecture.md`:**
  - §2 diagram: add `Cloud Run: language lookup` and its Scheduler
    job; arrow from it to `osp_analytics_<env>.repo_primary_language`;
    dotted arrow from `dim_repos` reading it as a source.
  - §3 table: row for `Cloud Run: language lookup` and
    `repo_primary_language`.
- **`docs/security.md`:**
  - §3.2: cross-reference this ADR; the token's usage shape is now
    precise.
- **`docs/roadmap.md`:**
  - M4 "Language lookup (§4.2). An ADR first, then the build." —
    tick the ADR half; the build splits into (a) the `osp-language-prod`
    module + unit tests (buildable without dev BQ), (b) the BQ swap
    integration (needs dev BQ), (c) the Terraform in M5.

## Review date

At cutover, with the first live run's observed request count and the
Oct-high-vs-Nov volume ratio. Review earlier if:

- A real `(unknown)` share above 5% on the live dashboard suggests the
  cache is under-fetching.
- GitHub changes rate limits or the `/repos/{owner}/{repo}` endpoint
  shape.

## References

- Roadmap §4.2 — the three approved decisions this ADR operates.
- Data contract §4.6 FM-16 (*pending* → replaced by §5 above),
  §5.7 (options A/B).
- Cost model §3 (free tiers), §4.4 (no DML rule), §6 (Scheduler slot
  accounting).
- Security doc §3.2 (token issuance and lifecycle).
- Access matrix §3 (dev has no Secret Manager), §4.2 (prod grants).
- ADR 0003 — the Cloud Run job pattern this ADR reuses (schedule shape,
  no platform retries, `--source` deploy).
- GitHub: [Rate limits for the REST API](https://docs.github.com/en/rest/overview/rate-limits-for-the-rest-api),
  [Get a repository](https://docs.github.com/en/rest/repos/repos#get-a-repository).
