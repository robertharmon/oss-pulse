"""One weekly language-lookup run: fetch candidates, prioritize, GitHub, swap.

The weekly ``osp-language-prod`` Cloud Run job calls ``run_language_once``
once per invocation. It composes the four `LanguageCacheBQClient`
operations + ``github_api.parse_response`` + ``cache.prioritize`` +
``cache.build_cache_row`` into one atomic swap of
``osp_analytics_<env>.repo_primary_language``:

1. ``bq_client.fetch_repo_set_since`` — the 90-day repo set from
   ``fct_events`` (ADR 0006 §3 "Repo set source").
2. ``bq_client.fetch_existing_cache`` — every current cache row,
   turned into a ``cache_snapshot: dict[int, CacheRow]`` for the
   priority sort and the merge.
3. ``cache.prioritize`` — order repos by ADR 0006 §3 priority buckets
   (new → stale → routine → not-yet-due).
4. For each repo in order:
   a. ``github_fetcher.fetch_repo(repo_id)`` → ``(status, headers, body)``.
   b. ``github_api.parse_response(status, headers, body)`` → ``GitHubResponse``.
   c. If ``http_status in {200, 404}``: ``cache.build_cache_row`` → add
      to the ``new_rows`` map. Other statuses (403 / 429 / 5xx) are
      dropped — the existing cache row stays authoritative per
      ADR 0006 §5 "per-repo errors ... keep the previous cache row".
5. Merge ``{**cache_snapshot, **new_rows}`` — new rows overwrite by
   ``repo_id``; untouched rows carry the last known language forward.
6. ``bq_client.drop_table(staging_fqn)`` — guards against duplicate
   rows when a prior run crashed between the load and the trailing
   drop (DROP TABLE IF EXISTS, so a clean prior run is a free no-op).
7. ``bq_client.load_cache_rows`` → staging.
8. ``bq_client.swap_staging_to_cache`` → atomic swap of the cache.
9. ``bq_client.drop_table`` → staging cleanup.
10. Return a ``RunReport`` summarizing what happened.

**Clock seam.** The orchestrator accepts an optional ``clock: Clock |
None`` kwarg. When provided, three ADR 0006 §3/§5 behaviors turn on:

1. **Per-request pacing.** After each ``github_fetcher.fetch_repo``,
   consult ``github_api.should_pause`` on the parsed
   ``rate_limit``; if the primary budget is low, ``clock.sleep_until``
   ``reset_at + 2 s``. Keeps the run off GitHub's secondary (429) path.
2. **Task-timeout break.** When ``clock.now() - started_at`` passes
   ``task_budget_seconds - timeout_grace_seconds``, stop iterating,
   flush the staging load, swap, drop, and return ``outcome =
   "timed_out"`` with ``repos_pending`` = unreached candidates.
3. **3-strike 429 bailout.** Three consecutive 429 responses exit the
   loop cleanly with ``outcome = "rate_limited"``. Non-429 responses
   reset the strike counter; the swap / drop still run so untouched
   existing rows carry forward via the merge.

``clock=None`` keeps the pre-seam behavior: iterate every repo, no
sleeping, no timeout checks. The integration test (recorded fetcher)
passes no clock; prod ``__main__`` passes a ``SystemClock``.

This module is pure w.r.t. its dependencies: every I/O surface arrives
as a Protocol so tests can drive the orchestrator with hand-rolled
fakes. The real-client wiring — opening ``bigquery.Client``, building
an HTTP ``GitHubFetcher`` over the token in Secret Manager, reading
env-var config — lands in a follow-up PR as ``__main__``.

Spec:
- ADR 0006 §2 (cache shape), §3 (priority order + repo set query),
  §4 (atomic swap), §5 (FM-16 per-repo routing — at this layer: 200
  and 404 write rows; other statuses skip).
- data_contract.md §5.7 (cache columns, grain).
- cost_model.md §10 (labels on every billable op — this layer passes
  ``config.labels`` through on every BQ call).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from osp_language.bq_io import LanguageCacheBQClient
from osp_language.cache import CacheRow, build_cache_row, prioritize
from osp_language.github_api import parse_response, should_pause


class Clock(Protocol):
    """Time source the orchestrator consults for pacing and task-timeout
    tracking. Declared here beside ``run_language_once`` so the
    ``__main__`` wiring imports one symbol.

    Two implementations:
    - ``osp_language.clock.SystemClock`` — wraps ``datetime.now(UTC)``
      and ``time.sleep`` for prod.
    - Hand-rolled test fakes advance a stored timestamp on
      ``sleep_until`` calls, so timeout and pacing tests stay
      deterministic without patching ``time``.

    ADR 0006 §3 "per-request pacing" and §3 step 4 "task-timeout path".
    """

    def now(self) -> datetime:
        """Return the current UTC-aware wall-clock time. Called at run
        start to anchor ``started_at`` and ``fetched_at``, and once
        after each ``fetch_repo`` iteration to check the task budget.
        """
        ...

    def sleep_until(self, target: datetime) -> None:
        """Block until ``target``. A ``target`` already in the past is a
        no-op — the caller's pacing rule is "sleep at least until the
        rate-limit reset", not "sleep a fixed interval".
        """
        ...


class GitHubFetcher(Protocol):
    """One call per repo: given a ``repo_id``, return the raw
    ``(status, headers, body)`` triple that ``github_api.parse_response``
    expects. Declared here beside the orchestrator so the (future)
    ``__main__`` PR can import the Protocol when wiring the real HTTP
    adapter.

    Implementations:
    - the real HTTP fetcher (PR 3) hits
      ``https://api.github.com/repositories/{repo_id}`` with the
      Secret-Manager-backed token;
    - the test fake (this PR) returns pre-canned responses per
      ``repo_id``.
    """

    def fetch_repo(self, repo_id: int) -> tuple[int, Mapping[str, str], bytes]:
        """Return the HTTP response for ``repo_id`` as a triple suitable
        for ``github_api.parse_response``. The fetcher owns its own
        transport; the orchestrator never sees a ``requests.Session`` or
        similar.
        """
        ...


# What counts as a "committed" per-repo result, i.e. one that writes a
# cache row. 200 writes the language (may be NULL for a repo with no
# detectable language); 404 writes NULL + ``not_found=True``. Any other
# status is skipped per ADR 0006 §5, and the existing cache row (if any)
# stays authoritative.
_CACHEABLE_STATUSES: frozenset[int] = frozenset({200, 404})

# ADR 0006 §3 "Repo set source" picks 90 days to match the longest
# window any mart reads (``mart_contributor_concentration``, contract
# §5.5).
_DEFAULT_CUTOFF_DAYS = 90

# Cloud Run task timeout for ``osp-language-prod`` per ADR 0003's job
# shape and ADR 0006 §1 ("Task timeout: 60 minutes, same as dbt").
_DEFAULT_TASK_BUDGET_SECONDS = 3600

# ADR 0006 §3 step 4: "when ~5 minutes of task-timeout remain, stop
# fetching, flush the staging table, swap, and log the number of repos
# still pending." 300 seconds is the five-minute grace.
_DEFAULT_TIMEOUT_GRACE_SECONDS = 300

# ADR 0006 §5 "Per-repo 429 (secondary)": exponential backoff; after 3
# consecutive, exit cleanly. The orchestrator tracks the streak and
# breaks the fetch loop on the third 429 in a row.
_RATE_LIMIT_STRIKE_LIMIT = 3


@dataclass(frozen=True)
class RunConfig:
    """Static, per-run config.

    - ``source_fqn``: ``fct_events`` FQN — ``bq_client.fetch_repo_set_since``
      queries it for the 90-day repo set.
    - ``cache_fqn``: ``repo_primary_language`` FQN — read before the
      run via ``fetch_existing_cache``, overwritten after via
      ``swap_staging_to_cache``.
    - ``staging_fqn``: ``repo_primary_language__staging`` FQN —
      ephemeral per run; load target then swap source then dropped.
    - ``labels``: ``{"component": "language", "env": "<env>"}`` — passed
      through on every BQ call (cost_model §10).
    - ``cutoff_days``: how far back to look for repos (ADR 0006 §3
      default 90).
    - ``task_budget_seconds``: the Cloud Run task-timeout budget in
      seconds; the orchestrator breaks the fetch loop when the elapsed
      wall-clock passes ``task_budget_seconds -
      timeout_grace_seconds``. Default 3600 (ADR 0006 §1 "Task timeout:
      60 minutes"). Ignored when ``clock is None``.
    - ``timeout_grace_seconds``: how many seconds before the Cloud Run
      task timeout to stop fetching, so the swap + drop still finish
      inside the budget. Default 300 (ADR 0006 §3 step 4). Ignored when
      ``clock is None``.
    """

    source_fqn: str
    cache_fqn: str
    staging_fqn: str
    labels: dict[str, str]
    cutoff_days: int = _DEFAULT_CUTOFF_DAYS
    task_budget_seconds: int = _DEFAULT_TASK_BUDGET_SECONDS
    timeout_grace_seconds: int = _DEFAULT_TIMEOUT_GRACE_SECONDS


RunOutcome = Literal["success", "no_candidates", "timed_out", "rate_limited"]


@dataclass(frozen=True)
class RunReport:
    """Everything one ``run_language_once`` call produced.

    - ``outcome``: ``"success"`` on a normal run; ``"no_candidates"``
      when ``fetch_repo_set_since`` returned an empty set (the run
      skips the staging / swap / drop sequence — there's nothing to
      write and nothing to supersede the existing cache);
      ``"timed_out"`` when the task-budget grace was hit before every
      prioritized repo was fetched (swap still runs — untouched rows
      carry forward); ``"rate_limited"`` when three consecutive 429s
      broke the loop (swap still runs for the same reason).
    - ``repos_attempted``: count of repos the orchestrator iterated
      (equal to ``len(ordered)`` on a full run; less on a ``timed_out``
      / ``rate_limited`` run).
    - ``repos_cached``: count of repos that produced a cache row this
      run (200 or 404 response).
    - ``repos_skipped``: count of repos whose response was 403 / 429 /
      5xx — their prior cache row (if any) carried forward unchanged.
    - ``repos_pending``: count of prioritized repos the run never
      reached. 0 on ``"success"`` / ``"no_candidates"``; > 0 on
      ``"timed_out"`` / ``"rate_limited"`` when the loop broke early.
      ADR 0006 §3 step 4 asks the run to "log the number of repos
      still pending"; this field is that count.
    - ``merged_row_count``: total rows written to staging (new rows +
      untouched existing rows).
    - ``started_at`` / ``finished_at``: UTC wall-clock of the run as a
      whole.
    """

    outcome: RunOutcome
    repos_attempted: int
    repos_cached: int
    repos_skipped: int
    merged_row_count: int
    started_at: datetime
    finished_at: datetime
    repos_pending: int = 0


def run_language_once(
    *,
    now: datetime,
    config: RunConfig,
    bq_client: LanguageCacheBQClient,
    github_fetcher: GitHubFetcher,
    clock: Clock | None = None,
) -> RunReport:
    """Run one weekly language-lookup execution. See module docstring.

    Returns a ``RunReport``; raises only on contract violations in the
    inputs (e.g., ``cutoff_days`` negative). Per-repo *HTTP-level*
    failures — 403, 429, 5xx, any status outside ``_CACHEABLE_STATUSES``
    — are tolerated and counted in ``repos_skipped``; the existing
    cache row (if any) carries forward via the merge. Lower-level
    exceptions from ``github_fetcher.fetch_repo`` (connection reset,
    DNS failure, SDK-raised errors) are **not** caught here and
    propagate per DECISIONS §6 fail-fast; the real HTTP ``GitHubFetcher``
    is the layer that decides what counts as retryable at the
    transport level.

    When ``clock`` is provided, three ADR 0006 behaviors turn on —
    per-request pacing (§3), task-timeout break (§3 step 4), and
    3-consecutive-429 bailout (§5 FM-16). ``clock=None`` keeps the
    pre-seam behavior for callers (and tests) that don't need them.
    """
    if config.cutoff_days < 0:
        raise ValueError(f"cutoff_days must be >= 0, got {config.cutoff_days}")

    started_at = now
    cutoff = now - timedelta(days=config.cutoff_days)

    candidate_set = bq_client.fetch_repo_set_since(
        source_fqn=config.source_fqn, cutoff=cutoff, labels=config.labels
    )

    if not candidate_set:
        # Nothing to fetch, nothing to merge. Skip the staging write +
        # swap + drop entirely — the existing cache is already correct.
        return RunReport(
            outcome="no_candidates",
            repos_attempted=0,
            repos_cached=0,
            repos_skipped=0,
            merged_row_count=0,
            started_at=started_at,
            finished_at=now,
        )

    existing_rows = bq_client.fetch_existing_cache(
        cache_fqn=config.cache_fqn, labels=config.labels
    )
    cache_snapshot: dict[int, CacheRow] = {row.repo_id: row for row in existing_rows}

    ordered = prioritize(list(candidate_set), cache_snapshot=cache_snapshot, now=now)

    # Clock-driven state: anchor for the task-budget elapsed check and
    # the running 429 streak counter. Both stay inert when clock is None
    # so the pre-seam behavior (iterate every repo, no pacing, no
    # timeout break) is preserved for callers that don't opt in.
    clock_started_at = clock.now() if clock is not None else None
    budget_cutoff_seconds = config.task_budget_seconds - config.timeout_grace_seconds
    rate_limit_streak = 0
    outcome: RunOutcome = "success"

    new_rows: dict[int, CacheRow] = {}
    repos_skipped = 0
    repos_attempted = 0
    for repo_id in ordered:
        status, headers, body = github_fetcher.fetch_repo(repo_id)
        response = parse_response(status, headers, body)
        repos_attempted += 1
        if response.http_status in _CACHEABLE_STATUSES:
            new_rows[repo_id] = build_cache_row(repo_id, response, fetched_at=now)
        else:
            # 403 / 429 / 5xx — ADR 0006 §5 says keep the previous
            # cache row. cache_snapshot carries it forward via the
            # merge below; no row gets written for this repo on this
            # run.
            repos_skipped += 1

        if clock is None or clock_started_at is None:
            continue

        # 3-strike 429 bailout first — ADR 0006 §5 FM-16. A 429 bumps
        # the streak; any non-429 (200 / 404 / 403 / 5xx) resets it.
        # Three in a row exits cleanly: the swap + drop below still
        # run so untouched existing rows carry forward via the merge.
        if response.http_status == 429:
            rate_limit_streak += 1
            if rate_limit_streak >= _RATE_LIMIT_STRIKE_LIMIT:
                outcome = "rate_limited"
                break
        else:
            rate_limit_streak = 0

        # Task-budget elapsed check — ADR 0006 §3 step 4. Post-fetch:
        # the first repo is always attempted so an upstream delay
        # before the orchestrator starts doesn't silently skip the
        # whole run.
        elapsed_seconds = (clock.now() - clock_started_at).total_seconds()
        if elapsed_seconds >= budget_cutoff_seconds:
            outcome = "timed_out"
            break

        # Per-request pacing — ADR 0006 §3. ``should_pause`` fires when
        # the primary budget is at or below the 50-request threshold;
        # sleep until the header-reported reset + 2 s of grace. Skip
        # on 429: the ADR §5 FM-16 response to a secondary rate-limit
        # is exponential backoff + 3-strike bailout above, not a
        # primary-reset sleep (primary reset can be an hour away and
        # the 3-strike exit handles the escalation).
        if response.http_status != 429 and should_pause(response.rate_limit):
            clock.sleep_until(response.rate_limit.reset_at + timedelta(seconds=2))

    repos_pending = len(ordered) - repos_attempted

    merged = {**cache_snapshot, **new_rows}
    merged_rows = list(merged.values())

    # Drop any stale staging before the WRITE_APPEND load. A prior
    # weekly run that crashed between load_cache_rows and the trailing
    # drop_table leaves staging populated; appending the merged set to
    # it would ship duplicates to the cache via the CREATE OR REPLACE
    # swap below, violating data_contract.md §5.7's one-row-per-repo_id
    # grain. drop_table is DROP TABLE IF EXISTS, so a clean prior run
    # (the common case) sees this as a free no-op.
    bq_client.drop_table(table_fqn=config.staging_fqn, labels=config.labels)
    bq_client.load_cache_rows(
        staging_fqn=config.staging_fqn,
        rows=merged_rows,
        labels=config.labels,
    )
    bq_client.swap_staging_to_cache(
        target_fqn=config.cache_fqn,
        staging_fqn=config.staging_fqn,
        labels=config.labels,
    )
    bq_client.drop_table(table_fqn=config.staging_fqn, labels=config.labels)

    return RunReport(
        outcome=outcome,
        repos_attempted=repos_attempted,
        repos_cached=len(new_rows),
        repos_skipped=repos_skipped,
        merged_row_count=len(merged_rows),
        started_at=started_at,
        finished_at=now,
        repos_pending=repos_pending,
    )


__all__ = [
    "Clock",
    "GitHubFetcher",
    "RunConfig",
    "RunReport",
    "run_language_once",
]
