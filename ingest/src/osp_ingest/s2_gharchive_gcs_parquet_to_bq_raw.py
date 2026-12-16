"""Stage 2 — load an hour's Parquet from GCS into ``raw_gharchive_events``.

Reads:  a Parquet blob in ``gs://osp-raw-events-<env>/`` that Stage 1
        (s1_gharchive_hour_to_gcs_parquet) wrote, plus that attempt's
        ``parquet_rows`` count (from the s1 ``IngestResult``).
Writes: one partition of ``osp_raw_<env>.raw_gharchive_events`` via a
        BigQuery load job with ``WRITE_TRUNCATE`` on the hour's partition,
        a merged ``{component, env, ingest_run_id}`` labels dict (per
        cost_model.md §10, with the attempt's ``ingest_run_id`` as the
        per-load pin), and FM-13 / FM-14 handled.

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
- cost_model.md §10 (``component`` + ``env`` labels on every billable
  operation; ``ingest_run_id`` pins the specific load attempt)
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
    return expected_hour.strftime("$%Y%m%d%H")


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

    Boundary semantics are strict ``>`` (matches BigQuery's "older than
    TTL" deletion rule): ``age == expiration_ms`` is NOT expired.
    """
    if partition_expiration_ms is None:
        return False
    age_ms = (now - expected_hour).total_seconds() * 1000
    return age_ms > partition_expiration_ms


def load_hour(
    *,
    gcs_uri: str,
    expected_hour: datetime,
    ingest_run_id: str,
    parquet_rows: int,
    raw_table_fqn: str,
    bq_client: BQClient,
    now: datetime,
    labels: dict[str, str] | None = None,
) -> S2Result:
    """Load the hour's Parquet into ``raw_gharchive_events``.

    Steps:
    1. Check FM-13 via ``partition_would_expire``. If true, return
       ``S2Result(outcome='failed', failure_mode='FM-13', ...)`` with a
       human-readable ``error_message`` — the caller never issues the
       load job.
    2. Call ``bq_client.load_parquet_from_gcs`` with the hour's
       partition decorator and a merged labels dict for cost_model.md
       §10 attribution: ``{**labels, "ingest_run_id": ingest_run_id}``.
       ``labels`` carries the run-level ``{"component": "ingest",
       "env": "<env>"}`` (DECISIONS §4) from the orchestrator;
       ``ingest_run_id`` keeps the attempt pinned so a specific load
       job stays identifiable in billing. ``labels=None`` preserves
       the pre-fix single-slot behavior until the impl commit lands.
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
    partition_expiration_ms = bq_client.get_partition_expiration_ms(raw_table_fqn)
    if partition_would_expire(
        expected_hour=expected_hour,
        now=now,
        partition_expiration_ms=partition_expiration_ms,
    ):
        return S2Result(
            outcome="failed",
            failure_mode="FM-13",
            bq_load_job_id=None,
            rows_loaded=None,
            error_message=(
                f"Refusing to load hour {expected_hour.isoformat()} into "
                f"{raw_table_fqn}: partition would already be expired "
                f"(age exceeds table's {partition_expiration_ms} ms expiration). "
                "Use the backfill twin instead (data_contract.md §4.1)."
            ),
        )

    load_outcome = bq_client.load_parquet_from_gcs(
        gcs_uri=gcs_uri,
        table_fqn=raw_table_fqn,
        partition_date=partition_decorator_for_hour(expected_hour),
        labels={**(labels or {}), "ingest_run_id": ingest_run_id},
    )

    if load_outcome.rows_loaded != parquet_rows:
        return S2Result(
            outcome="failed",
            failure_mode="FM-14",
            bq_load_job_id=load_outcome.bq_load_job_id,
            rows_loaded=load_outcome.rows_loaded,
            error_message=(
                f"Reconciliation failed: parquet_rows={parquet_rows} but "
                f"rows_loaded={load_outcome.rows_loaded}. Rows stay in raw; "
                "staging ignores them (§4.2); next attempt's WRITE_TRUNCATE "
                "replaces them."
            ),
        )

    return S2Result(
        outcome="success",
        failure_mode=None,
        bq_load_job_id=load_outcome.bq_load_job_id,
        rows_loaded=load_outcome.rows_loaded,
        error_message=None,
    )
