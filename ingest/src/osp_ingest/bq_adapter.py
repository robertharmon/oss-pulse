"""Concrete ``BQClient`` adapter backed by ``google.cloud.bigquery``.

Implements the ``BQClient`` Protocol declared in
``s2_gharchive_gcs_parquet_to_bq_raw``. s2's pure logic depends only on
the Protocol; this adapter is the one real-SDK implementation. Unit
tests substitute a hand-rolled fake with the same shape; integration
tests against dev BigQuery exercise this adapter directly.

Spec:
- data_contract.md §4.1 (raw_gharchive_events partitioning: hourly on
  ``created_at``, 3-day retention — the adapter reads the expiration so
  s2's FM-13 check can refuse an already-expired hour)
- data_contract.md §4.6 FM-14 (``rows_loaded`` must equal
  ``parquet_rows``; the adapter surfaces BigQuery's ``output_rows``)
- cost_model.md §10 (``component`` label on every billable operation)

Resource management: the caller owns the ``bigquery.Client`` lifetime
via ``with`` (DECISIONS §7). This adapter does not construct or close
the client.
"""

from __future__ import annotations

from google.cloud import bigquery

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

        Implementation notes (for the green commit):
        - ``self._client.get_table(table_fqn)`` is a free metadata read.
        - The partition expiration lives on ``table.time_partitioning``
          as ``expiration_ms``; both the field and the enclosing object
          can be ``None``.
        """
        raise NotImplementedError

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

        Implementation notes (for the green commit):
        - Destination is ``f"{table_fqn}{partition_date}"`` — the
          ``$YYYYMMDDHH`` decorator scopes the write to one partition.
        - ``LoadJobConfig(source_format=PARQUET,
          write_disposition=WRITE_TRUNCATE, labels=labels)``.
        - Block on ``job.result()`` so a load failure raises inside the
          adapter (DECISIONS §6, fail-fast). The caller's s2 logic then
          converts the exception into an ``S2Result(outcome='failed')``.
        - Return ``LoadJobOutcome(bq_load_job_id=job.job_id,
          rows_loaded=job.output_rows)``.
        """
        raise NotImplementedError


__all__ = ["BigQueryAdapter"]
