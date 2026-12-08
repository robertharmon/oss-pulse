"""Stage 2 — load an hour's Parquet from GCS into ``raw_gharchive_events``.

Reads:  a Parquet blob in ``gs://osp-raw-events-<env>/`` that Stage 1
        (s1_gharchive_hour_to_gcs_parquet) wrote, plus that attempt's
        ``parquet_rows`` count (from the s1 ``IngestResult``).
Writes: one partition of ``osp_raw_<env>.raw_gharchive_events`` via a
        BigQuery load job with ``WRITE_TRUNCATE`` on the hour's partition,
        the attempt's ``ingest_run_id`` as the job's ``component`` label,
        and FM-13 / FM-14 handled.

**Pure logic + Protocol seam.** This module declares a ``BQClient``
Protocol and depends only on it, never on ``google-cloud-bigquery``.
The real adapter (``google-cloud-bigquery``) lands in a later PR
behind this same Protocol, after dev BigQuery is reachable; tests here
use a fake implementation in-process.

Spec:
- data_contract.md §4.1 (``raw_gharchive_events`` schema, partitioning,
  retention)
- data_contract.md §4.6 FM-13 (refuse to load into a partition that
  would expire on arrival)
- data_contract.md §4.6 FM-14 (``parquet_rows`` ≠ ``rows_loaded`` ->
  the attempt is recorded ``failed``)
- cost_model.md §10 (``component`` label on every billable operation)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

# The outcome vocabulary for s2 is narrower than s1: s2 doesn't fetch,
# so there's no "missing" outcome. A load-level failure is "failed".
S2Outcome = Literal["success", "failed"]


@dataclass(frozen=True)
class LoadJobOutcome:
    """What a ``BQClient.load_parquet_from_gcs`` call returned.

    Shape matches what the audit row (data_contract.md §4.5) needs from
    the load: the job id and the count of rows BigQuery reports loaded.
    """

    bq_load_job_id: str
    rows_loaded: int


@dataclass(frozen=True)
class S2Result:
    """One s2 attempt's outcome. Columns map to the audit row fields
    s1's ``IngestResult`` doesn't fill (``rows_loaded``,
    ``bq_load_job_id``), plus the ``failure_mode`` / ``error_message``
    fields when ``outcome='failed'``.
    """

    outcome: S2Outcome
    failure_mode: str | None
    bq_load_job_id: str | None
    rows_loaded: int | None
    error_message: str | None


class BQClient(Protocol):
    """The two BigQuery operations s2 needs. Implementations:
    the real ``google.cloud.bigquery.Client``-backed adapter at cutover,
    plus the in-test fake.
    """

    def get_partition_expiration_ms(self, table_fqn: str) -> int | None:
        """Return the table's partition expiration in milliseconds, or
        ``None`` if the table has no partition expiration (the backfill
        twin per data_contract.md §4.1).
        """
        ...

    def load_parquet_from_gcs(
        self,
        *,
        gcs_uri: str,
        table_fqn: str,
        partition_date: str,
        labels: dict[str, str],
    ) -> LoadJobOutcome:
        """Issue a BigQuery load job with ``WRITE_TRUNCATE`` on the
        given hour-aligned partition. ``labels`` includes ``component``
        per cost_model.md §10.
        """
        ...


def partition_decorator_for_hour(expected_hour: datetime) -> str:
    """Format the ``$YYYYMMDDHH`` partition decorator BigQuery expects
    for an hour-aligned time-unit partition on a TIMESTAMP column.
    """
    raise NotImplementedError


def partition_would_expire(
    *,
    expected_hour: datetime,
    now: datetime,
    partition_expiration_ms: int | None,
) -> bool:
    """FM-13 pre-check: would this hour's partition have already
    expired by the time the load lands?

    Returns ``True`` when the partition is older than the table's
    partition expiration. Returns ``False`` when the table has no
    partition expiration (the backfill twin) or the hour is fresh
    enough. The caller refuses the load when this returns ``True``.
    """
    raise NotImplementedError


def load_hour(
    *,
    gcs_uri: str,
    expected_hour: datetime,
    ingest_run_id: str,
    parquet_rows: int,
    raw_table_fqn: str,
    bq_client: BQClient,
    now: datetime,
) -> S2Result:
    """Load the hour's Parquet into ``raw_gharchive_events``.

    Steps:
    1. Check FM-13 via ``partition_would_expire``. If true, return
       ``S2Result(outcome='failed', failure_mode='FM-13', ...)`` with a
       human-readable ``error_message`` — the caller never issues the
       load job.
    2. Call ``bq_client.load_parquet_from_gcs`` with the hour's
       partition decorator and a ``component`` label set to the
       attempt's ``ingest_run_id`` (cost_model.md §10 ties billing to
       the attempt).
    3. Reconcile: if ``LoadJobOutcome.rows_loaded != parquet_rows``,
       return ``S2Result(outcome='failed', failure_mode='FM-14', ...)``
       with the mismatch quoted in ``error_message``. The rows stay in
       raw; staging ignores them (data_contract.md §4.2) and the next
       attempt's ``WRITE_TRUNCATE`` replaces them.
    4. Otherwise return ``S2Result(outcome='success', ...)``.

    Pure w.r.t. the BQ seam: all BigQuery calls go through ``bq_client``.
    The caller owns the real client's lifetime via ``with`` (DECISIONS §7).

    This function does **not** write the audit row — that remains the
    responsibility of the orchestrator that chains s1 + s2.
    """
    raise NotImplementedError
