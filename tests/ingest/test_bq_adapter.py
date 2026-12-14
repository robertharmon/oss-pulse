"""Red tests for the real-SDK ``BigQueryAdapter``.

Covers:
- data_contract.md §4.1 — ``raw_gharchive_events`` is partitioned hourly
  on ``created_at`` with a 3-day expiration; backfill twin has no
  expiration (adapter surfaces ``None``).
- data_contract.md §4.6 FM-14 — the adapter surfaces BigQuery's
  ``output_rows`` as ``LoadJobOutcome.rows_loaded``.
- cost_model.md §10 — ``component`` label on every billable operation;
  adapter passes ``labels`` through to the load job.

Pattern follows ``tests/ingest/test_s2_gharchive_gcs_parquet_to_bq_raw.py``:
hand-rolled ``@dataclass`` fakes that record calls in lists. No
``unittest.mock``, no ``MagicMock``. The fake replaces
``google.cloud.bigquery.Client`` passed into ``BigQueryAdapter``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

import pytest
from google.cloud import bigquery

from osp_ingest.bq_adapter import BigQueryAdapter
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import LoadJobOutcome

# -----------------------------------------------------------------------------
# Constants
# -----------------------------------------------------------------------------

RAW_TABLE_FQN = "proj.osp_raw_dev.raw_gharchive_events"
GCS_URI = "gs://osp-raw-events-dev/2026/12/07/10.parquet"
PARTITION_DATE = "$2026120710"
THREE_DAYS_MS = 3 * 24 * 60 * 60 * 1000  # 259_200_000 ms = 3 days per §4.1


# -----------------------------------------------------------------------------
# Hand-rolled fakes — no Mock/MagicMock (per task spec).
# -----------------------------------------------------------------------------


@dataclass
class FakeTimePartitioning:
    expiration_ms: int | None = THREE_DAYS_MS


@dataclass
class FakeTable:
    time_partitioning: FakeTimePartitioning | None = field(
        default_factory=FakeTimePartitioning
    )


@dataclass
class FakeLoadJob:
    job_id: str = "job_default"
    output_rows: int = 0
    result_calls: list[None] = field(default_factory=list)

    def result(self) -> None:
        self.result_calls.append(None)


@dataclass
class FakeBQSDKClient:
    """Fake standing in for ``google.cloud.bigquery.Client``.

    Records every call so tests can assert on arguments and call counts.
    """

    table_return: FakeTable = field(default_factory=FakeTable)
    load_job_return: FakeLoadJob = field(default_factory=FakeLoadJob)
    get_table_calls: list[str] = field(default_factory=list)
    load_calls: list[dict[str, Any]] = field(default_factory=list)

    def get_table(self, table_ref: str) -> FakeTable:
        self.get_table_calls.append(table_ref)
        return self.table_return

    def load_table_from_uri(
        self,
        source_uris: str,
        destination: str,
        *,
        job_config: bigquery.LoadJobConfig,
    ) -> FakeLoadJob:
        self.load_calls.append(
            {
                "source_uris": source_uris,
                "destination": destination,
                "job_config": job_config,
            }
        )
        return self.load_job_return


# -----------------------------------------------------------------------------
# get_partition_expiration_ms
# -----------------------------------------------------------------------------


class TestGetPartitionExpirationMs:
    def test_calls_get_table_with_given_fqn(self) -> None:
        fake = FakeBQSDKClient()
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        adapter.get_partition_expiration_ms(RAW_TABLE_FQN)

        assert fake.get_table_calls == [RAW_TABLE_FQN]

    def test_returns_expiration_ms_when_present(self) -> None:
        # 3 days in ms = 259_200_000 per data_contract.md §4.1.
        fake = FakeBQSDKClient(
            table_return=FakeTable(
                time_partitioning=FakeTimePartitioning(expiration_ms=THREE_DAYS_MS)
            )
        )
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.get_partition_expiration_ms(RAW_TABLE_FQN)

        assert got == THREE_DAYS_MS

    def test_returns_none_when_time_partitioning_is_none_backfill_twin(self) -> None:
        # §4.1: backfill twin has no partition expiration.
        fake = FakeBQSDKClient(table_return=FakeTable(time_partitioning=None))
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.get_partition_expiration_ms(RAW_TABLE_FQN)

        assert got is None

    def test_returns_none_when_expiration_ms_is_none(self) -> None:
        # time_partitioning exists but expiration_ms is unset.
        fake = FakeBQSDKClient(
            table_return=FakeTable(
                time_partitioning=FakeTimePartitioning(expiration_ms=None)
            )
        )
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.get_partition_expiration_ms(RAW_TABLE_FQN)

        assert got is None


# -----------------------------------------------------------------------------
# load_parquet_from_gcs
# -----------------------------------------------------------------------------


def _call_load(fake: FakeBQSDKClient, **overrides: Any) -> LoadJobOutcome:
    adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))
    kwargs: dict[str, Any] = {
        "gcs_uri": GCS_URI,
        "table_fqn": RAW_TABLE_FQN,
        "partition_date": PARTITION_DATE,
        "labels": {"component": "run_001"},
    }
    kwargs.update(overrides)
    return adapter.load_parquet_from_gcs(**kwargs)


class TestLoadParquetFromGcs:
    def test_source_uri_is_the_gcs_uri_given(self) -> None:
        fake = FakeBQSDKClient()
        _call_load(fake)

        assert len(fake.load_calls) == 1
        assert fake.load_calls[0]["source_uris"] == GCS_URI

    def test_destination_is_fqn_with_partition_decorator(self) -> None:
        # f"{table_fqn}{partition_date}" scopes WRITE_TRUNCATE to one partition.
        fake = FakeBQSDKClient()
        _call_load(fake)

        destination = fake.load_calls[0]["destination"]
        assert destination == f"{RAW_TABLE_FQN}{PARTITION_DATE}"

    def test_job_config_source_format_is_parquet(self) -> None:
        fake = FakeBQSDKClient()
        _call_load(fake)

        job_config = fake.load_calls[0]["job_config"]
        assert job_config.source_format == bigquery.SourceFormat.PARQUET

    def test_job_config_write_disposition_is_write_truncate(self) -> None:
        fake = FakeBQSDKClient()
        _call_load(fake)

        job_config = fake.load_calls[0]["job_config"]
        assert job_config.write_disposition == bigquery.WriteDisposition.WRITE_TRUNCATE

    def test_job_config_labels_pass_through_component(self) -> None:
        # cost_model.md §10: component label on every billable operation.
        fake = FakeBQSDKClient()
        _call_load(fake, labels={"component": "run-xyz"})

        job_config = fake.load_calls[0]["job_config"]
        assert job_config.labels == {"component": "run-xyz"}

    def test_outcome_bq_load_job_id_equals_job_job_id(self) -> None:
        fake = FakeBQSDKClient(
            load_job_return=FakeLoadJob(job_id="job_abc", output_rows=12345)
        )

        outcome = _call_load(fake)

        assert outcome.bq_load_job_id == "job_abc"

    @pytest.mark.failure_mode("FM-14")
    def test_outcome_rows_loaded_equals_job_output_rows(self) -> None:
        # §4.6 FM-14: adapter surfaces output_rows as rows_loaded so s2
        # can reconcile against parquet_rows.
        fake = FakeBQSDKClient(
            load_job_return=FakeLoadJob(job_id="job_abc", output_rows=12345)
        )

        outcome = _call_load(fake)

        assert outcome.rows_loaded == 12345

    def test_blocks_on_job_result_so_failures_raise(self) -> None:
        # DECISIONS §6 fail-fast: adapter blocks on job.result() so a load
        # failure raises inside the adapter.
        fake = FakeBQSDKClient()
        _call_load(fake)

        assert len(fake.load_job_return.result_calls) == 1
