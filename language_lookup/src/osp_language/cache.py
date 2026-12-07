"""The `repo_primary_language` cache: schema, row builder, priority sort.

Writes: one row per `repo_id` into
`osp_analytics_<env>.repo_primary_language` (contract §5.7).

The writer runs weekly on `osp-language-prod` and lands rows via load
jobs plus a `CREATE OR REPLACE` atomic swap (ADR 0006 §4). This module
owns the pure logic — schema, row construction, priority sort — so the
BQ-side wrapper in a later PR stays a thin adapter over
`load_table_from_json` and the staging-swap DDL.

Spec:
- data_contract.md §5.7 (cache columns, grain, dbt-reads-as-source).
- docs/adr/0006-language-lookup.md §2 (table shape), §3 (priority
  order), §5 (per-repo FM-16 routing — translated here into cache-row
  fields, not log levels).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

# pyarrow ships no py.typed marker; stubs live in a separate third-party
# package we chose not to add.
import pyarrow as pa  # type: ignore[import-untyped]

from osp_language.github_api import GitHubResponse

# BigQuery TIMESTAMP columns are UTC with microsecond precision — same
# choice as RAW_SCHEMA and AUDIT_SCHEMA in the ingest package.
_UTC_US = pa.timestamp("us", tz="UTC")


# CACHE_SCHEMA is the BigQuery-facing schema for
# osp_analytics_<env>.repo_primary_language (data_contract.md §5.7).
# REQUIRED (``nullable=False``) matches the contract's non-nullable
# columns; the load job rejects nulls there (DECISIONS §6, fail-fast).
CACHE_SCHEMA: pa.Schema = pa.schema(
    [
        pa.field("repo_id", pa.int64(), nullable=False),
        pa.field("primary_language", pa.string(), nullable=True),
        pa.field("fetched_at", _UTC_US, nullable=False),
        pa.field("http_status", pa.int64(), nullable=False),
        pa.field("not_found", pa.bool_(), nullable=False),
    ]
)


@dataclass(frozen=True)
class CacheRow:
    """One row of ``repo_primary_language`` (data_contract.md §5.7).

    Field order and types match ``CACHE_SCHEMA``.
    """

    repo_id: int
    primary_language: str | None
    fetched_at: datetime
    http_status: int
    not_found: bool


def build_cache_row(
    repo_id: int,
    response: GitHubResponse,
    *,
    fetched_at: datetime,
) -> CacheRow:
    """Turn a parsed GitHub response into a ``CacheRow`` for ``repo_id``.

    Copies ``primary_language``, ``http_status`` and ``not_found`` from
    the response verbatim; stamps ``fetched_at`` from the caller so tests
    can control the clock. The caller of ``parse_response`` already
    decided the response is one it wants to cache (per-repo errors like
    403/429/5xx typically *don't* write a row — ADR 0006 §5 — so the
    caller skips `build_cache_row` for those).

    Spec: data_contract.md §5.7 (column semantics).
    """
    return CacheRow(
        repo_id=repo_id,
        primary_language=response.primary_language,
        fetched_at=fetched_at,
        http_status=response.http_status,
        not_found=response.not_found,
    )


# Window used to classify cache rows as "stale" (bucket b) vs. "routine"
# (bucket c). ADR 0006 §3: >=14 days is stale, >=7 days is routine.
_STALE_DAYS = 14
_ROUTINE_DAYS = 7


def prioritize(
    candidate_repo_ids: list[int],
    *,
    cache_snapshot: dict[int, CacheRow],
    now: datetime,
) -> list[int]:
    """Return ``candidate_repo_ids`` ordered by ADR 0006 §3 priority.

    - **(a) New:** repos in ``candidate_repo_ids`` with no entry in
      ``cache_snapshot``.
    - **(b) Stale:** repos whose cache row's ``fetched_at`` is older
      than 14 days before ``now``. In steady state this is empty — the
      weekly cadence covers every repo in bucket (c) first — but
      populates after a run that ran short on rate limit.
    - **(c) Routine:** repos whose cache row's ``fetched_at`` is older
      than 7 days before ``now``. Covers ~100% of the population at
      weekly cadence.
    - **(d) Not yet due:** repos whose cache row's ``fetched_at`` is
      within the last 7 days. Returned at the end of the list so the
      caller can still touch them with left-over rate-limit budget;
      the task-timeout path (ADR 0006 §3 step 4) typically stops before
      reaching them.

    Within each bucket, repos are ordered by ``fetched_at`` ascending
    (oldest first); bucket (a) repos are ordered by ``repo_id`` ascending,
    so the output is deterministic regardless of ``candidate_repo_ids``'s
    input order. The result's length equals the input's length — no
    repos are dropped.

    Spec: ADR 0006 §3 "priority order" with the §3 bucket-(b)
    steady-state note.
    """
    new: list[int] = []
    stale: list[tuple[datetime, int]] = []
    routine: list[tuple[datetime, int]] = []
    not_yet_due: list[tuple[datetime, int]] = []
    stale_cutoff = now - timedelta(days=_STALE_DAYS)
    routine_cutoff = now - timedelta(days=_ROUTINE_DAYS)
    for repo_id in candidate_repo_ids:
        row = cache_snapshot.get(repo_id)
        if row is None:
            new.append(repo_id)
        elif row.fetched_at <= stale_cutoff:
            stale.append((row.fetched_at, repo_id))
        elif row.fetched_at <= routine_cutoff:
            routine.append((row.fetched_at, repo_id))
        else:
            not_yet_due.append((row.fetched_at, repo_id))
    new.sort()
    stale.sort()
    routine.sort()
    not_yet_due.sort()
    return (
        new
        + [rid for _, rid in stale]
        + [rid for _, rid in routine]
        + [rid for _, rid in not_yet_due]
    )
