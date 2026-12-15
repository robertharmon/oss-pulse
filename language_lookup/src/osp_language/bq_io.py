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

from osp_language.cache import CACHE_SCHEMA, CacheRow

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
    """The five BigQuery operations the weekly orchestrator needs.

    Declared here beside the real adapter so the (future) orchestrator
    PR imports one symbol. Satisfied structurally by the
    ``BigQueryAdapter`` class below and by hand-rolled test fakes
    (no ``unittest.mock``) — same pattern as ingest's ``AuditBQClient``
    (S21).

    Every method takes ``labels: dict[str, str]`` for cost attribution
    (cost_model §10). Query jobs and load jobs carry them; the free
    ``tabledata.list`` reads in ``fetch_existing_cache`` don't bill
    but still accept the kwarg for API symmetry.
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

    def fetch_existing_cache(
        self, *, cache_fqn: str, labels: dict[str, str]
    ) -> list[CacheRow]:
        """Return every row of ``cache_fqn`` as a list of ``CacheRow``.

        Reads via ``tabledata.list`` (free, same pattern as the audit
        adapter's ``fetch_prior_attempts``). The cache is small by
        design — tens of thousands of rows at worst (ADR 0006 §3 note
        on volume) — so the full-table read fits one API call budget.

        Caller converts to ``dict[int, CacheRow]`` for ``prioritize``;
        the adapter stays list-shaped because the ``tabledata.list``
        response is naturally ordered-and-unkeyed.

        Returns an empty list when the table is empty or doesn't exist
        yet — the orchestrator treats "no cache" the same as "every
        repo is bucket (a) new", so the first run after cutover doesn't
        need a bootstrap step.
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
    fields: list[bigquery.SchemaField] = []
    for pa_field in CACHE_SCHEMA:
        bq_type = _PA_TO_BQ_TYPE[str(pa_field.type)]
        mode = "NULLABLE" if pa_field.nullable else "REQUIRED"
        fields.append(bigquery.SchemaField(pa_field.name, bq_type, mode=mode))
    return fields


def _cache_row_to_json(row: CacheRow) -> dict[str, Any]:
    """ISO-8601 serialization for the ``fetched_at`` TIMESTAMP column;
    other columns pass through. Matches the audit-adapter's
    ``_audit_row_to_json`` shape in ``ingest/.../bq_adapter.py``.
    """
    return {
        "repo_id": row.repo_id,
        "primary_language": row.primary_language,
        "fetched_at": row.fetched_at.isoformat(),
        "http_status": row.http_status,
        "not_found": row.not_found,
    }


def _bq_row_to_cache_row(row: Any) -> CacheRow:
    """Build a ``CacheRow`` from a ``bigquery.Row``-like mapping, the
    read-side counterpart to ``_cache_row_to_json``. Mirrors
    ``_bq_row_to_audit_row`` in ``ingest/.../bq_adapter.py``.
    """
    return CacheRow(
        repo_id=row["repo_id"],
        primary_language=row["primary_language"],
        fetched_at=row["fetched_at"],
        http_status=row["http_status"],
        not_found=row["not_found"],
    )


class BigQueryAdapter:
    """Concrete ``LanguageCacheBQClient`` backed by ``google.cloud.bigquery``.

    Thin wrapper — the orchestrator holds the loop, pacing, and FM-16
    routing logic. This adapter just talks to BigQuery.
    """

    def __init__(self, client: bigquery.Client) -> None:
        self._client = client

    def fetch_existing_cache(
        self, *, cache_fqn: str, labels: dict[str, str]
    ) -> list[CacheRow]:
        # `list_rows` (tabledata.list) is free per data_contract §4.5's
        # audit-table pattern. Cache is tiny by ADR 0006 §3 volume note,
        # so reading the whole table is fine. labels unused here —
        # tabledata.list doesn't bill — but accepted for API symmetry
        # with the billable siblings (see Protocol docstring).
        return [_bq_row_to_cache_row(row) for row in self._client.list_rows(cache_fqn)]

    def fetch_repo_set_since(
        self, *, source_fqn: str, cutoff: datetime, labels: dict[str, str]
    ) -> set[int]:
        # Literal-interpolated cutoff per ADR 0006 §3: the cutoff is
        # computed in Python at job start and embedded as a BQ TIMESTAMP
        # literal. `cutoff` is internally generated (never user input),
        # so f-string interpolation carries no injection risk. FQN is
        # backtick-quoted; same caller-owned convention as the audit
        # integration test's FQNs.
        query = (
            f"SELECT DISTINCT repo_id FROM `{source_fqn}` "  # noqa: S608
            f"WHERE event_hour >= TIMESTAMP('{cutoff.isoformat()}')"
        )
        job_config = bigquery.QueryJobConfig(labels=labels)
        job = self._client.query(query, job_config=job_config)
        return {row["repo_id"] for row in job.result()}

    def load_cache_rows(
        self,
        *,
        staging_fqn: str,
        rows: list[CacheRow],
        labels: dict[str, str],
    ) -> None:
        payload = [_cache_row_to_json(row) for row in rows]
        job_config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
            write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
            schema=_cache_schema_fields(),
            labels=labels,
        )
        job = self._client.load_table_from_json(
            payload, staging_fqn, job_config=job_config
        )
        job.result()

    def swap_staging_to_cache(
        self,
        *,
        target_fqn: str,
        staging_fqn: str,
        labels: dict[str, str],
    ) -> None:
        # One DDL bills the 10 MB per-query minimum (ADR 0006 §4).
        # CREATE OR REPLACE is atomic — readers see either the old or
        # the new table, never an intermediate state.
        query = (
            f"CREATE OR REPLACE TABLE `{target_fqn}` "  # noqa: S608
            f"AS SELECT * FROM `{staging_fqn}`"
        )
        job_config = bigquery.QueryJobConfig(labels=labels)
        job = self._client.query(query, job_config=job_config)
        job.result()

    def drop_table(self, *, table_fqn: str, labels: dict[str, str]) -> None:
        # IF EXISTS keeps post-swap cleanup and recovery-from-crash
        # idempotent — a dropped-already staging table is not an error.
        # Labels on the query job for cost_model §10 attribution.
        query = f"DROP TABLE IF EXISTS `{table_fqn}`"
        job_config = bigquery.QueryJobConfig(labels=labels)
        job = self._client.query(query, job_config=job_config)
        job.result()


__all__ = [
    "BigQueryAdapter",
    "LanguageCacheBQClient",
]
