"""Concrete adapter backed by ``google.cloud.bigquery``.

Implements two Protocols: ``BQClient`` from ``s2_gharchive_gcs_parquet_to_bq_raw``
(partition-metadata read + Parquet load), and ``AuditBQClient`` from
``raw_ingest_audit`` (per-hour priors read + one-row append). One adapter
class so one ``bigquery.Client`` serves both responsibilities during an
attempt.

Spec:
- data_contract.md §4.1 (raw_gharchive_events partitioning: hourly on
  ``created_at``, 3-day retention — the adapter reads the expiration so
  s2's FM-13 check can refuse an already-expired hour)
- data_contract.md §4.5 (raw_ingest_audit: load-jobs-only writes,
  ``tabledata.list`` reads — the audit table is tiny by design)
- data_contract.md §4.6 FM-14 (``rows_loaded`` must equal
  ``parquet_rows``; the adapter surfaces BigQuery's ``output_rows``)
- cost_model.md §10 (``component`` label on every billable operation)

Resource management: the caller owns the ``bigquery.Client`` lifetime
via ``with`` (DECISIONS §7). This adapter does not construct or close
the client.
"""

from __future__ import annotations

from datetime import datetime

from google.cloud import bigquery

from osp_ingest.raw_ingest_audit import AuditRow
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import LoadJobOutcome


class BigQueryAdapter:
    """Real-SDK implementation of the ``BQClient`` Protocol.

    One instance wraps one ``bigquery.Client``. The client's lifetime is
    the caller's concern; this adapter stores the reference and uses it.
    """

    def __init__(self, client: bigquery.Client) -> None:
        self._client = client

    def get_partition_expiration_ms(self, table_fqn: str) -> int | None:
        """Return the table's partition expiration in milliseconds, or
        ``None`` if the table has no partition expiration (the backfill
        twin per data_contract.md §4.1).

        ``self._client.get_table`` is a free metadata read. The partition
        expiration lives on ``table.time_partitioning.expiration_ms``;
        both the field and the enclosing ``time_partitioning`` object
        can be ``None``.
        """
        table = self._client.get_table(table_fqn)
        time_partitioning = table.time_partitioning
        if time_partitioning is None:
            return None
        expiration_ms = time_partitioning.expiration_ms
        if expiration_ms is None:
            return None
        return int(expiration_ms)

    def load_parquet_from_gcs(
        self,
        *,
        gcs_uri: str,
        table_fqn: str,
        partition_date: str,
        labels: dict[str, str],
    ) -> LoadJobOutcome:
        """Issue a BigQuery load job with ``WRITE_TRUNCATE`` on the
        given hour-aligned partition.

        Destination is ``f"{table_fqn}{partition_date}"`` — the
        ``$YYYYMMDDHH`` decorator scopes the write to one partition.
        ``job.result()`` blocks so a load failure raises inside the
        adapter (DECISIONS §6, fail-fast); s2's caller converts the
        exception into an ``S2Result(outcome='failed')``.
        """
        job_config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.PARQUET,
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
            labels=labels,
        )
        job = self._client.load_table_from_uri(
            gcs_uri,
            f"{table_fqn}{partition_date}",
            job_config=job_config,
        )
        job.result()
        return LoadJobOutcome(
            bq_load_job_id=job.job_id,
            rows_loaded=job.output_rows,
        )

    def fetch_prior_attempts(
        self, *, table_fqn: str, event_hour: datetime
    ) -> list[AuditRow]:
        """Return every ``raw_ingest_audit`` row for ``event_hour``.

        Reads via ``client.list_rows`` (``tabledata.list``, free per
        data_contract.md §4.5). The audit table is unpartitioned and
        small (``tables.tf`` ``raw_ingest_audit`` comment), so iterating
        and filtering in Python is cheap and stays free.
        """
        raise NotImplementedError

    def append_audit_row(
        self, *, table_fqn: str, row: AuditRow, labels: dict[str, str]
    ) -> None:
        """Append one ``AuditRow`` via ``load_table_from_json``.

        ``WRITE_APPEND`` with an explicit schema built from
        ``AUDIT_SCHEMA``; load jobs only (cost_model §4.4). ``labels``
        carries ``component`` per cost_model §10. ``job.result()``
        blocks so a load failure raises (DECISIONS §6).
        """
        raise NotImplementedError


__all__ = ["BigQueryAdapter"]
