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
from typing import Any

from google.cloud import bigquery

from osp_ingest.raw_ingest_audit import AUDIT_SCHEMA, AuditRow
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import LoadJobOutcome

# pyarrow → BigQuery type string mapping for the AUDIT_SCHEMA fields.
# Narrow on purpose: the audit schema uses only these three types
# (data_contract §4.5); a new pyarrow type here means a new contract
# column and belongs in the same PR.
_PA_TO_BQ_TYPE: dict[str, str] = {
    "string": "STRING",
    "int64": "INTEGER",
    "timestamp[us, tz=UTC]": "TIMESTAMP",
}


def _audit_schema_fields() -> list[bigquery.SchemaField]:
    """Build the BigQuery schema the audit load job needs from
    ``AUDIT_SCHEMA``. One source of truth — the pyarrow schema in
    ``raw_ingest_audit`` — so a contract column change can't drift
    between the two.
    """
    fields = []
    for field in AUDIT_SCHEMA:
        bq_type = _PA_TO_BQ_TYPE[str(field.type)]
        mode = "NULLABLE" if field.nullable else "REQUIRED"
        fields.append(bigquery.SchemaField(field.name, bq_type, mode=mode))
    return fields


def _audit_row_to_json(row: AuditRow) -> dict[str, Any]:
    """Shape an ``AuditRow`` as a JSON-serialisable dict for
    ``load_table_from_json``. TIMESTAMP columns become ISO-8601 strings
    (``AUDIT_SCHEMA`` uses microsecond-precision UTC; ``isoformat``
    preserves both).
    """
    return {
        "ingest_run_id": row.ingest_run_id,
        "event_hour": row.event_hour.isoformat(),
        "trigger": row.trigger,
        "attempt_number": row.attempt_number,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat(),
        "outcome": row.outcome,
        "failure_mode": row.failure_mode,
        "http_status": row.http_status,
        "bytes_downloaded": row.bytes_downloaded,
        "lines_read": row.lines_read,
        "parquet_rows": row.parquet_rows,
        "rows_loaded": row.rows_loaded,
        "gcs_uri": row.gcs_uri,
        "bq_load_job_id": row.bq_load_job_id,
        "error_message": row.error_message,
    }


def _bq_row_to_audit_row(row: Any) -> AuditRow:
    """Convert a ``bigquery.Row`` (mapping-access) into an ``AuditRow``.
    Timestamps come back as tz-aware ``datetime``; other columns are
    plain scalars or ``None``.
    """
    return AuditRow(
        ingest_run_id=row["ingest_run_id"],
        event_hour=row["event_hour"],
        trigger=row["trigger"],
        attempt_number=row["attempt_number"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        outcome=row["outcome"],
        failure_mode=row["failure_mode"],
        http_status=row["http_status"],
        bytes_downloaded=row["bytes_downloaded"],
        lines_read=row["lines_read"],
        parquet_rows=row["parquet_rows"],
        rows_loaded=row["rows_loaded"],
        gcs_uri=row["gcs_uri"],
        bq_load_job_id=row["bq_load_job_id"],
        error_message=row["error_message"],
    )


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
        return [
            _bq_row_to_audit_row(row)
            for row in self._client.list_rows(table_fqn)
            if row["event_hour"] == event_hour
        ]

    def append_audit_row(
        self, *, table_fqn: str, row: AuditRow, labels: dict[str, str]
    ) -> None:
        """Append one ``AuditRow`` via ``load_table_from_json``.

        ``WRITE_APPEND`` with an explicit schema built from
        ``AUDIT_SCHEMA``; load jobs only (cost_model §4.4). ``labels``
        carries ``component`` per cost_model §10. ``job.result()``
        blocks so a load failure raises (DECISIONS §6).
        """
        job_config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
            write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
            schema=_audit_schema_fields(),
            labels=labels,
        )
        job = self._client.load_table_from_json(
            [_audit_row_to_json(row)],
            table_fqn,
            job_config=job_config,
        )
        job.result()


__all__ = ["BigQueryAdapter"]
