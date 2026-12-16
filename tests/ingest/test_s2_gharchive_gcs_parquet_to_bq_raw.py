"""Red tests for s2 pure logic: GCS Parquet -> raw_gharchive_events.

Covers:
- data_contract.md §4.1 (hourly partitioning, 3-day retention)
- data_contract.md §4.6 FM-13 (refuse to load an already-expired partition)
- data_contract.md §4.6 FM-14 (parquet_rows != rows_loaded -> failed)
- cost_model.md §10 (``component`` label on every billable operation)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import (
    LoadJobOutcome,
    S2Result,
    load_hour,
    partition_decorator_for_hour,
    partition_would_expire,
)

# -----------------------------------------------------------------------------
# Test fake for the BQClient Protocol — hand-rolled per task spec (no Mock).
# -----------------------------------------------------------------------------

THREE_DAYS_MS = 3 * 24 * 60 * 60 * 1000  # 3 days in ms, matches §4.1 retention
RAW_TABLE_FQN = "proj.osp_raw_dev.raw_gharchive_events"
GCS_URI = "gs://osp-raw-events-dev/2026/12/07/10.parquet"


@dataclass
class FakeBQClient:
    """In-process fake for the ``BQClient`` Protocol.

    Records every call so tests can assert on arguments and call counts.
    """

    expiration_ms_return: int | None = THREE_DAYS_MS
    load_return: LoadJobOutcome = field(
        default_factory=lambda: LoadJobOutcome(
            bq_load_job_id="job_default", rows_loaded=0
        )
    )
    get_expiration_calls: list[str] = field(default_factory=list)
    load_calls: list[dict[str, object]] = field(default_factory=list)

    def get_partition_expiration_ms(self, table_fqn: str) -> int | None:
        self.get_expiration_calls.append(table_fqn)
        return self.expiration_ms_return

    def load_parquet_from_gcs(
        self,
        *,
        gcs_uri: str,
        table_fqn: str,
        partition_date: str,
        labels: dict[str, str],
    ) -> LoadJobOutcome:
        self.load_calls.append(
            {
                "gcs_uri": gcs_uri,
                "table_fqn": table_fqn,
                "partition_date": partition_date,
                "labels": labels,
            }
        )
        return self.load_return


# -----------------------------------------------------------------------------
# partition_decorator_for_hour
# -----------------------------------------------------------------------------


class TestPartitionDecoratorForHour:
    def test_basic_format_dollar_prefix_and_ten_digits(self) -> None:
        # 2026-12-07 10:00 UTC -> "$2026120710"
        got = partition_decorator_for_hour(datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC))
        assert got == "$2026120710"

    def test_pads_single_digit_month_day_hour(self) -> None:
        # 2026-01-02 03:00 UTC -> "$2026010203"
        got = partition_decorator_for_hour(datetime(2026, 1, 2, 3, 0, 0, tzinfo=UTC))
        assert got == "$2026010203"

    def test_utc_aware_input(self) -> None:
        # Ambiguity flagged in report: spec doesn't say naive-vs-aware.
        # Pin UTC-aware as the convention (s1 emits UTC-aware datetimes).
        got = partition_decorator_for_hour(datetime(2024, 11, 30, 23, 0, 0, tzinfo=UTC))
        assert got == "$2024113023"


# -----------------------------------------------------------------------------
# partition_would_expire — FM-13 pre-check
# -----------------------------------------------------------------------------


class TestPartitionWouldExpire:
    @pytest.mark.failure_mode("FM-13")
    def test_true_when_age_exceeds_expiration(self) -> None:
        # now - expected_hour = 4 days > 3 days -> expired
        expected_hour = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
        now = expected_hour + timedelta(days=4)
        assert (
            partition_would_expire(
                expected_hour=expected_hour,
                now=now,
                partition_expiration_ms=THREE_DAYS_MS,
            )
            is True
        )

    @pytest.mark.failure_mode("FM-13")
    def test_false_when_hour_is_fresh(self) -> None:
        # 1 hour old << 3 days -> not expired
        expected_hour = datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)
        now = expected_hour + timedelta(hours=1)
        assert (
            partition_would_expire(
                expected_hour=expected_hour,
                now=now,
                partition_expiration_ms=THREE_DAYS_MS,
            )
            is False
        )

    @pytest.mark.failure_mode("FM-13")
    def test_false_when_expiration_is_none_backfill_twin(self) -> None:
        # Backfill twin per §4.1 has no partition expiration; any age -> False.
        expected_hour = datetime(2024, 1, 1, 0, 0, 0, tzinfo=UTC)
        now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)
        assert (
            partition_would_expire(
                expected_hour=expected_hour,
                now=now,
                partition_expiration_ms=None,
            )
            is False
        )

    @pytest.mark.failure_mode("FM-13")
    def test_strict_greater_than_at_boundary(self) -> None:
        # Ambiguity flagged in report: spec could support >= or >.
        # Resolved to strict > so a partition exactly at its expiration is
        # still considered loadable (BigQuery deletes "older than" the TTL).
        expected_hour = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
        now = expected_hour + timedelta(milliseconds=THREE_DAYS_MS)  # exactly 3d
        assert (
            partition_would_expire(
                expected_hour=expected_hour,
                now=now,
                partition_expiration_ms=THREE_DAYS_MS,
            )
            is False
        )

    @pytest.mark.failure_mode("FM-13")
    def test_realistic_three_day_table_four_day_old_hour_expires(self) -> None:
        expected_hour = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
        now = expected_hour + timedelta(days=4)
        assert (
            partition_would_expire(
                expected_hour=expected_hour,
                now=now,
                partition_expiration_ms=THREE_DAYS_MS,
            )
            is True
        )

    @pytest.mark.failure_mode("FM-13")
    def test_realistic_three_day_table_one_hour_old_fresh(self) -> None:
        expected_hour = datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)
        now = expected_hour + timedelta(hours=1)
        assert (
            partition_would_expire(
                expected_hour=expected_hour,
                now=now,
                partition_expiration_ms=THREE_DAYS_MS,
            )
            is False
        )


# -----------------------------------------------------------------------------
# load_hour — orchestration of FM-13 check, load call, FM-14 reconciliation
# -----------------------------------------------------------------------------


def _fresh_hour_and_now() -> tuple[datetime, datetime]:
    expected_hour = datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)
    now = expected_hour + timedelta(hours=1)
    return expected_hour, now


class TestLoadHour:
    def test_happy_path_returns_success_with_job_id_and_rows(self) -> None:
        expected_hour, now = _fresh_hour_and_now()
        fake = FakeBQClient(
            expiration_ms_return=THREE_DAYS_MS,
            load_return=LoadJobOutcome(bq_load_job_id="job_abc", rows_loaded=12345),
        )

        result = load_hour(
            gcs_uri=GCS_URI,
            expected_hour=expected_hour,
            ingest_run_id="run_001",
            parquet_rows=12345,
            raw_table_fqn=RAW_TABLE_FQN,
            bq_client=fake,
            now=now,
        )

        assert result == S2Result(
            outcome="success",
            failure_mode=None,
            bq_load_job_id="job_abc",
            rows_loaded=12345,
            error_message=None,
        )

    def test_happy_path_labels_merge_component_env_plus_ingest_run_id(
        self,
    ) -> None:
        # Pins cost_model.md §10 (``component`` + ``env`` labels on every
        # billable op) merged with the per-attempt ``ingest_run_id`` pin,
        # and the FM-13 partition decorator format at the s2/BQ seam.
        expected_hour, now = _fresh_hour_and_now()
        fake = FakeBQClient(
            expiration_ms_return=THREE_DAYS_MS,
            load_return=LoadJobOutcome(bq_load_job_id="job_abc", rows_loaded=12345),
        )

        load_hour(
            gcs_uri=GCS_URI,
            expected_hour=expected_hour,
            ingest_run_id="run_001",
            parquet_rows=12345,
            raw_table_fqn=RAW_TABLE_FQN,
            bq_client=fake,
            now=now,
            labels={"component": "ingest", "env": "dev"},
        )

        assert len(fake.load_calls) == 1
        call = fake.load_calls[0]
        assert call == {
            "gcs_uri": GCS_URI,
            "table_fqn": RAW_TABLE_FQN,
            # 2026-12-07 10:00 UTC -> "$2026120710"
            "partition_date": "$2026120710",
            "labels": {
                "component": "ingest",
                "env": "dev",
                "ingest_run_id": "run_001",
            },
        }

    def test_load_hour_labels_default_none_produces_only_ingest_run_id(
        self,
    ) -> None:
        # When the caller omits ``labels``, the merged dict passed to the
        # BQ adapter must carry only the attempt pin — no stray
        # ``component`` slot (the pre-fix behavior overwrote the
        # cost_model.md §10 slot with ``ingest_run_id``).
        expected_hour, now = _fresh_hour_and_now()
        fake = FakeBQClient(
            expiration_ms_return=THREE_DAYS_MS,
            load_return=LoadJobOutcome(bq_load_job_id="job_abc", rows_loaded=12345),
        )

        load_hour(
            gcs_uri=GCS_URI,
            expected_hour=expected_hour,
            ingest_run_id="run_001",
            parquet_rows=12345,
            raw_table_fqn=RAW_TABLE_FQN,
            bq_client=fake,
            now=now,
        )

        assert len(fake.load_calls) == 1
        assert fake.load_calls[0]["labels"] == {"ingest_run_id": "run_001"}

    @pytest.mark.failure_mode("FM-13")
    def test_fm13_refusal_sets_failed_and_never_calls_load(self) -> None:
        # 4 days > 3 days -> partition would expire; pre-flight refuse.
        expected_hour = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
        now = expected_hour + timedelta(days=4)
        fake = FakeBQClient(expiration_ms_return=THREE_DAYS_MS)

        result = load_hour(
            gcs_uri=GCS_URI,
            expected_hour=expected_hour,
            ingest_run_id="run_002",
            parquet_rows=12345,
            raw_table_fqn=RAW_TABLE_FQN,
            bq_client=fake,
            now=now,
        )

        assert result.outcome == "failed"
        assert result.failure_mode == "FM-13"
        assert result.bq_load_job_id is None
        assert result.rows_loaded is None
        assert result.error_message is not None
        # Load must never be issued on FM-13 — this is a pre-flight refusal.
        assert fake.load_calls == []

    @pytest.mark.failure_mode("FM-13")
    def test_fm13_skipped_when_partition_expiration_none_backfill_twin(
        self,
    ) -> None:
        # Backfill twin: 100-day-old hour still loads successfully.
        expected_hour = datetime(2026, 8, 29, 10, 0, 0, tzinfo=UTC)
        now = expected_hour + timedelta(days=100)
        fake = FakeBQClient(
            expiration_ms_return=None,
            load_return=LoadJobOutcome(bq_load_job_id="job_backfill", rows_loaded=777),
        )

        result = load_hour(
            gcs_uri=GCS_URI,
            expected_hour=expected_hour,
            ingest_run_id="run_003",
            parquet_rows=777,
            raw_table_fqn=RAW_TABLE_FQN,
            bq_client=fake,
            now=now,
        )

        assert result.outcome == "success"
        assert len(fake.load_calls) == 1

    @pytest.mark.failure_mode("FM-14")
    def test_fm14_reconciliation_failure_populates_job_id_and_rows(
        self,
    ) -> None:
        # Load happened but rows_loaded (12300) != parquet_rows (12345).
        expected_hour, now = _fresh_hour_and_now()
        fake = FakeBQClient(
            expiration_ms_return=THREE_DAYS_MS,
            load_return=LoadJobOutcome(bq_load_job_id="job_xyz", rows_loaded=12300),
        )

        result = load_hour(
            gcs_uri=GCS_URI,
            expected_hour=expected_hour,
            ingest_run_id="run_004",
            parquet_rows=12345,
            raw_table_fqn=RAW_TABLE_FQN,
            bq_client=fake,
            now=now,
        )

        assert result.outcome == "failed"
        assert result.failure_mode == "FM-14"
        # Unlike FM-13, the load DID happen — those fields are populated.
        assert result.bq_load_job_id == "job_xyz"
        assert result.rows_loaded == 12300
        assert result.error_message is not None

    @pytest.mark.failure_mode("FM-14")
    def test_fm14_error_message_includes_both_numbers(self) -> None:
        # Operator must see both numbers without opening the BQ job.
        expected_hour, now = _fresh_hour_and_now()
        fake = FakeBQClient(
            expiration_ms_return=THREE_DAYS_MS,
            load_return=LoadJobOutcome(bq_load_job_id="job_xyz", rows_loaded=12300),
        )

        result = load_hour(
            gcs_uri=GCS_URI,
            expected_hour=expected_hour,
            ingest_run_id="run_004",
            parquet_rows=12345,
            raw_table_fqn=RAW_TABLE_FQN,
            bq_client=fake,
            now=now,
        )

        assert result.error_message is not None
        assert "12345" in result.error_message
        assert "12300" in result.error_message
