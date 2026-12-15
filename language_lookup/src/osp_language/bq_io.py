"""BigQuery adapter for the language-lookup cache (ADR 0006 §2, §4).

Four BigQuery operations the (future) weekly orchestrator composes into
one atomic swap of ``osp_analytics_<env>.repo_primary_language``:

1. ``fetch_repo_set_since`` — ``SELECT DISTINCT repo_id FROM <fct_events>
   WHERE event_hour >= TIMESTAMP('<iso cutoff>')``. The cutoff is
   literal-interpolated per ADR 0006 §3 "Repo set source": the cutoff
   is computed in Python once per run and embedded in the SQL. Keeps
   BigQuery's free result cache applicable (same query text run at the
   same cadence gets cached between retries).
2. ``load_cache_rows`` — ``load_table_from_json`` append of ``CacheRow``
   values into the staging table. Load jobs are free (cost_model §4.4)
   and ``WRITE_APPEND`` is the only write mode the adapter exposes.
3. ``swap_staging_to_cache`` — ``CREATE OR REPLACE TABLE <target> AS
   SELECT * FROM <staging>``. One query job, 10 MB per-query minimum
   (ADR 0006 §4). Makes the week's cache update atomic.
4. ``drop_table`` — ``DROP TABLE IF EXISTS``. Idempotent cleanup of the
   staging table post-swap; also the recovery call when a prior run
   left staging behind.

Every method takes ``labels: dict[str, str]`` and threads them into
the underlying job's config. cost_model.md §10 requires every
billable operation (load job, query job) to carry the ``component`` +
``env`` labels for cost attribution.

Resource management: the caller owns the ``bigquery.Client`` lifetime
via ``with`` (DECISIONS §7). This module does not construct or close
the client.

Spec:
- ADR 0006 §2 (table shape), §3 (literal-interpolated cutoff query),
  §4 (atomic swap), §5 (FM-16 routing — at the adapter layer the
  job-failure modes are the SDK's exceptions; the orchestrator maps
  them per §5).
- data_contract.md §5.7 (cache columns, grain).
- cost_model.md §4.4 (load jobs free; DML banned), §10 (``component``
  + ``env`` labels on every billable operation).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from google.cloud import bigquery

from osp_language.cache import CacheRow

# pyarrow → BigQuery type string mapping for the ``CACHE_SCHEMA``
# fields. Narrow on purpose: the cache schema uses only these four
# types (data_contract.md §5.7). A new pyarrow type here means a new
# contract column and belongs in the same PR.
_PA_TO_BQ_TYPE: dict[str, str] = {
    "int64": "INTEGER",
    "string": "STRING",
    "timestamp[us, tz=UTC]": "TIMESTAMP",
    "bool": "BOOLEAN",
}


class LanguageCacheBQClient(Protocol):
    """The four BigQuery operations the weekly orchestrator needs.

    Declared here beside the real adapter so the (future) orchestrator
    PR imports one symbol. Satisfied structurally by the
    ``BigQueryAdapter`` class below and by hand-rolled test fakes
    (no ``unittest.mock``) — same pattern as ingest's ``AuditBQClient``
    (S21).

    Every method takes ``labels: dict[str, str]`` for cost attribution
    (cost_model §10).
    """

    def fetch_repo_set_since(
        self, *, source_fqn: str, cutoff: datetime, labels: dict[str, str]
    ) -> set[int]:
        """Return every distinct ``repo_id`` in ``source_fqn`` with
        ``event_hour >= cutoff``. One query job with the cutoff
        interpolated as a literal ``TIMESTAMP('<iso>')`` per
        ADR 0006 §3.
        """
        ...

    def load_cache_rows(
        self,
        *,
        staging_fqn: str,
        rows: list[CacheRow],
        labels: dict[str, str],
    ) -> None:
        """Append ``rows`` into ``staging_fqn`` via ``load_table_from_json``.
        Load-jobs-only (cost_model §4.4). The job blocks on
        ``job.result()`` so a failure to load raises (DECISIONS §6).
        """
        ...

    def swap_staging_to_cache(
        self,
        *,
        target_fqn: str,
        staging_fqn: str,
        labels: dict[str, str],
    ) -> None:
        """``CREATE OR REPLACE TABLE <target> AS SELECT * FROM <staging>``.
        One query job. Atomic — ADR 0006 §4.
        """
        ...

    def drop_table(self, *, table_fqn: str, labels: dict[str, str]) -> None:
        """``DROP TABLE IF EXISTS <table_fqn>``. Idempotent — called
        post-swap and on recovery when a prior run left staging behind.
        """
        ...


def _cache_schema_fields() -> list[bigquery.SchemaField]:
    """Build the BigQuery schema the cache load job needs from
    ``CACHE_SCHEMA``. One source of truth — the pyarrow schema in
    ``osp_language.cache`` — so a contract column change can't drift
    between the two.
    """
    raise NotImplementedError


def _cache_row_to_json(row: CacheRow) -> dict[str, Any]:
    """ISO-8601 serialization for the ``fetched_at`` TIMESTAMP column;
    other columns pass through. Matches the audit-adapter's
    ``_audit_row_to_json`` shape in ``ingest/.../bq_adapter.py``.
    """
    raise NotImplementedError


class BigQueryAdapter:
    """Concrete ``LanguageCacheBQClient`` backed by ``google.cloud.bigquery``.

    Thin wrapper — the orchestrator holds the loop, pacing, and FM-16
    routing logic. This adapter just talks to BigQuery.
    """

    def __init__(self, client: bigquery.Client) -> None:
        self._client = client

    def fetch_repo_set_since(
        self, *, source_fqn: str, cutoff: datetime, labels: dict[str, str]
    ) -> set[int]:
        raise NotImplementedError

    def load_cache_rows(
        self,
        *,
        staging_fqn: str,
        rows: list[CacheRow],
        labels: dict[str, str],
    ) -> None:
        raise NotImplementedError

    def swap_staging_to_cache(
        self,
        *,
        target_fqn: str,
        staging_fqn: str,
        labels: dict[str, str],
    ) -> None:
        raise NotImplementedError

    def drop_table(self, *, table_fqn: str, labels: dict[str, str]) -> None:
        raise NotImplementedError


__all__ = [
    "BigQueryAdapter",
    "LanguageCacheBQClient",
]
