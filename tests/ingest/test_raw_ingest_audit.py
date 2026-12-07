"""Red tests for `raw_ingest_audit`.

Covers data_contract.md §4.5 (schema + semantics), §3.3 (retry/alert
rule — FM-01/03/04/05 availability vs FM-06/09/12 content) and
RUNBOOK §3.2 (WARNING on attempts 1-2, ERROR on attempt 3 for
availability failures on schedule trigger).
"""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime

import pyarrow as pa  # type: ignore[import-untyped]
import pytest

from osp_ingest.raw_ingest_audit import (
    AUDIT_SCHEMA,
    AVAILABILITY_FAILURE_MODES,
    AuditRow,
    build_audit_row,
    compute_attempt_number,
    log_outcome,
)
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    IngestResult,
    Outcome,
    Trigger,
)

# -----------------------------------------------------------------------------
# AUDIT_SCHEMA — data_contract.md §4.5
# -----------------------------------------------------------------------------

_UTC_US = pa.timestamp("us", tz="UTC")

# Contract §4.5 column table, in declaration order.
_CONTRACT_FIELDS: list[tuple[str, pa.DataType, bool]] = [
    ("ingest_run_id", pa.string(), False),
    ("event_hour", _UTC_US, False),
    ("trigger", pa.string(), False),
    ("attempt_number", pa.int64(), False),
    ("started_at", _UTC_US, False),
    ("finished_at", _UTC_US, False),
    ("outcome", pa.string(), False),
    ("failure_mode", pa.string(), True),
    ("http_status", pa.int64(), True),
    ("bytes_downloaded", pa.int64(), True),
    ("lines_read", pa.int64(), True),
    ("parquet_rows", pa.int64(), True),
    ("rows_loaded", pa.int64(), True),
    ("gcs_uri", pa.string(), True),
    ("bq_load_job_id", pa.string(), True),
    ("error_message", pa.string(), True),
]


def test_audit_schema_has_sixteen_fields() -> None:
    assert len(AUDIT_SCHEMA) == 16


def test_audit_schema_field_names_in_contract_order() -> None:
    expected = [name for name, _t, _n in _CONTRACT_FIELDS]
    assert AUDIT_SCHEMA.names == expected


@pytest.mark.parametrize(
    ("name", "arrow_type", "nullable"),
    _CONTRACT_FIELDS,
    ids=[name for name, _t, _n in _CONTRACT_FIELDS],
)
def test_audit_schema_field_type_and_nullability(
    name: str, arrow_type: pa.DataType, nullable: bool
) -> None:
    assert name in AUDIT_SCHEMA.names, (
        f"AUDIT_SCHEMA is missing contract §4.5 column {name!r}"
    )
    field = AUDIT_SCHEMA.field(name)
    assert field.type == arrow_type
    assert field.nullable is nullable


# -----------------------------------------------------------------------------
# AVAILABILITY_FAILURE_MODES — data_contract.md §3.3
# -----------------------------------------------------------------------------


def test_availability_failure_modes_set() -> None:
    """FM-01, FM-03, FM-04, FM-05 are the availability failure modes (§3.3)."""
    # Constant-under-test on the left reads clearer than ruff's suggested flip.
    assert AVAILABILITY_FAILURE_MODES == frozenset({"FM-01", "FM-03", "FM-04", "FM-05"})  # noqa: SIM300


# -----------------------------------------------------------------------------
# build_audit_row — data_contract.md §4.5
# -----------------------------------------------------------------------------

_HOUR_STR = "2026-11-10-05"
_EVENT_HOUR = datetime(2026, 11, 10, 5, tzinfo=UTC)
_STARTED = datetime(2026, 11, 10, 6, 15, 0, tzinfo=UTC)
_FINISHED = datetime(2026, 11, 10, 6, 15, 7, tzinfo=UTC)
_RUN_ID = "11111111-1111-1111-1111-111111111111"


def _ingest_result(
    *,
    outcome: Outcome,
    failure_mode: str | None,
    trigger: Trigger = "schedule",
    bytes_downloaded: int | None = None,
    lines_read: int | None = None,
    parquet_rows: int | None = None,
    gcs_uri: str | None = None,
    error_message: str | None = None,
    ingest_run_id: str = _RUN_ID,
) -> IngestResult:
    return IngestResult(
        hour=_HOUR_STR,
        expected_hour=_EVENT_HOUR,
        ingest_run_id=ingest_run_id,
        trigger=trigger,
        started_at=_STARTED,
        finished_at=_FINISHED,
        outcome=outcome,
        failure_mode=failure_mode,
        bytes_downloaded=bytes_downloaded,
        lines_read=lines_read,
        parquet_rows=parquet_rows,
        gcs_uri=gcs_uri,
        error_message=error_message,
    )


def test_build_audit_row_success_copies_every_field() -> None:
    """Full populated success row — every shared field copied from IngestResult."""
    result = _ingest_result(
        outcome="success",
        failure_mode=None,
        bytes_downloaded=7_000_000,
        lines_read=6_000,
        parquet_rows=6_000,
        gcs_uri="gs://osp-raw-dev/hour=2026-11-10-05/part-0.parquet",
    )
    row = build_audit_row(
        result,
        attempt_number=1,
        rows_loaded=6_000,
        http_status=200,
        bq_load_job_id="job_abc",
    )
    assert isinstance(row, AuditRow)
    assert row.ingest_run_id == _RUN_ID
    assert row.event_hour == _EVENT_HOUR
    assert row.trigger == "schedule"
    assert row.attempt_number == 1
    assert row.started_at == _STARTED
    assert row.finished_at == _FINISHED
    assert row.outcome == "success"
    assert row.failure_mode is None
    assert row.http_status == 200
    assert row.bytes_downloaded == 7_000_000
    assert row.lines_read == 6_000
    assert row.parquet_rows == 6_000
    assert row.rows_loaded == 6_000
    assert row.gcs_uri == "gs://osp-raw-dev/hour=2026-11-10-05/part-0.parquet"
    assert row.bq_load_job_id == "job_abc"
    assert row.error_message is None


def test_build_audit_row_missing_hour_fm01() -> None:
    """FM-01: missing hour (404). lines_read/parquet_rows/gcs_uri all None."""
    result = _ingest_result(
        outcome="missing",
        failure_mode="FM-01",
        bytes_downloaded=None,
        lines_read=None,
        parquet_rows=None,
        gcs_uri=None,
        error_message="HTTP 404",
    )
    row = build_audit_row(result, attempt_number=1, http_status=404)
    assert row.outcome == "missing"
    assert row.failure_mode == "FM-01"
    assert row.http_status == 404
    assert row.lines_read is None
    assert row.parquet_rows is None
    assert row.gcs_uri is None
    assert row.rows_loaded is None
    assert row.bq_load_job_id is None
    assert row.error_message == "HTTP 404"


def test_build_audit_row_failed_content_fm06() -> None:
    """FM-06: missing/null required field. Parsed before validating,
    so lines_read is populated; never built a parquet table.
    """
    result = _ingest_result(
        outcome="failed",
        failure_mode="FM-06",
        bytes_downloaded=7_200_000,
        lines_read=6_123,
        parquet_rows=None,
        gcs_uri=None,
        error_message="missing required field 'actor.id' in record 42",
    )
    row = build_audit_row(result, attempt_number=1, http_status=200)
    assert row.outcome == "failed"
    assert row.failure_mode == "FM-06"
    assert row.bytes_downloaded == 7_200_000
    assert row.lines_read == 6_123
    assert row.parquet_rows is None
    assert row.rows_loaded is None
    assert row.gcs_uri is None
    assert row.bq_load_job_id is None
    assert row.error_message == "missing required field 'actor.id' in record 42"


def test_build_audit_row_defaults_optional_kwargs_to_none() -> None:
    result = _ingest_result(
        outcome="failed",
        failure_mode="FM-03",
        error_message="connection reset",
    )
    row = build_audit_row(result, attempt_number=2)
    assert row.rows_loaded is None
    assert row.http_status is None
    assert row.bq_load_job_id is None


# -----------------------------------------------------------------------------
# compute_attempt_number — data_contract.md §3.3, §4.5
# -----------------------------------------------------------------------------


def _audit(
    *,
    outcome: Outcome,
    trigger: Trigger,
    started_at: datetime,
    attempt_number: int = 1,
    failure_mode: str | None = None,
) -> AuditRow:
    return AuditRow(
        ingest_run_id=f"run-{started_at.isoformat()}",
        event_hour=_EVENT_HOUR,
        trigger=trigger,
        attempt_number=attempt_number,
        started_at=started_at,
        finished_at=started_at,
        outcome=outcome,
        failure_mode=failure_mode,
        http_status=None,
        bytes_downloaded=None,
        lines_read=None,
        parquet_rows=None,
        rows_loaded=None,
        gcs_uri=None,
        bq_load_job_id=None,
        error_message=None,
    )


_T1 = datetime(2026, 11, 10, 6, 15, tzinfo=UTC)
_T2 = datetime(2026, 11, 10, 7, 15, tzinfo=UTC)
_T3 = datetime(2026, 11, 10, 8, 15, tzinfo=UTC)
_T4 = datetime(2026, 11, 10, 9, 15, tzinfo=UTC)
_T5 = datetime(2026, 11, 10, 10, 15, tzinfo=UTC)


def test_compute_attempt_number_empty_schedule() -> None:
    assert compute_attempt_number([], trigger="schedule") == 1


def test_compute_attempt_number_one_prior_failure() -> None:
    priors = [
        _audit(
            outcome="failed", trigger="schedule", started_at=_T1, failure_mode="FM-01"
        )
    ]
    assert compute_attempt_number(priors, trigger="schedule") == 2


def test_compute_attempt_number_two_prior_failures() -> None:
    priors = [
        _audit(
            outcome="failed", trigger="schedule", started_at=_T1, failure_mode="FM-01"
        ),
        _audit(
            outcome="failed", trigger="schedule", started_at=_T2, failure_mode="FM-01"
        ),
    ]
    assert compute_attempt_number(priors, trigger="schedule") == 3


def test_compute_attempt_number_four_prior_failures_reports_truthfully() -> None:
    """§4.5: function reports truthfully past 3; the caller decides when to stop."""
    priors = [
        _audit(outcome="failed", trigger="schedule", started_at=t, failure_mode="FM-01")
        for t in (_T1, _T2, _T3, _T4)
    ]
    assert compute_attempt_number(priors, trigger="schedule") == 5


def test_compute_attempt_number_resets_after_success() -> None:
    """Only the latest failure since the most recent success counts (§3.3)."""
    priors = [
        _audit(
            outcome="failed", trigger="schedule", started_at=_T1, failure_mode="FM-01"
        ),
        _audit(outcome="success", trigger="schedule", started_at=_T2),
        _audit(
            outcome="failed", trigger="schedule", started_at=_T3, failure_mode="FM-01"
        ),
    ]
    assert compute_attempt_number(priors, trigger="schedule") == 2


def test_compute_attempt_number_replay_always_one() -> None:
    """§4.5: 1 for replay, regardless of priors."""
    priors = [
        _audit(
            outcome="failed", trigger="schedule", started_at=_T1, failure_mode="FM-01"
        ),
        _audit(
            outcome="failed", trigger="schedule", started_at=_T2, failure_mode="FM-01"
        ),
        _audit(
            outcome="failed", trigger="schedule", started_at=_T3, failure_mode="FM-01"
        ),
    ]
    assert compute_attempt_number(priors, trigger="replay") == 1


def test_compute_attempt_number_backfill_always_one() -> None:
    """§4.5: 1 for backfill, regardless of priors."""
    priors = [
        _audit(
            outcome="failed", trigger="schedule", started_at=_T1, failure_mode="FM-01"
        ),
        _audit(
            outcome="failed", trigger="schedule", started_at=_T2, failure_mode="FM-01"
        ),
    ]
    assert compute_attempt_number(priors, trigger="backfill") == 1


def test_compute_attempt_number_ignores_non_schedule_prior_failures() -> None:
    """§3.3: 'retry rule' names scheduled attempts specifically — replay/backfill
    failures don't advance the schedule attempt count.
    """
    priors = [
        _audit(
            outcome="failed", trigger="schedule", started_at=_T1, failure_mode="FM-01"
        ),
        _audit(
            outcome="failed", trigger="replay", started_at=_T2, failure_mode="FM-06"
        ),
    ]
    assert compute_attempt_number(priors, trigger="schedule") == 2


def test_compute_attempt_number_is_order_independent() -> None:
    """Pass priors out of started_at order; result matches sorted-input result.

    Latest failure is at _T3; success at _T2; earlier failure at _T1. The
    function must sort internally — counts failures after the most recent
    success — and arrive at 1 regardless of input ordering.
    """
    priors_sorted = [
        _audit(
            outcome="failed", trigger="schedule", started_at=_T1, failure_mode="FM-01"
        ),
        _audit(outcome="success", trigger="schedule", started_at=_T2),
        _audit(
            outcome="failed", trigger="schedule", started_at=_T3, failure_mode="FM-01"
        ),
    ]
    expected = 2  # one failure after the _T2 success → attempt 2
    # Test-only shuffle for order-independence; not security-sensitive.
    rng = random.Random(0)  # noqa: S311
    for _ in range(5):
        shuffled = priors_sorted[:]
        rng.shuffle(shuffled)
        assert compute_attempt_number(shuffled, trigger="schedule") == expected


# -----------------------------------------------------------------------------
# log_outcome — RUNBOOK §3.2 and §1 alert routing
# -----------------------------------------------------------------------------

_TEST_LOGGER_NAME = "osp_ingest.test_raw_ingest_audit"


def _row(
    *,
    outcome: Outcome,
    trigger: Trigger,
    attempt_number: int,
    failure_mode: str | None,
) -> AuditRow:
    return AuditRow(
        ingest_run_id=_RUN_ID,
        event_hour=_EVENT_HOUR,
        trigger=trigger,
        attempt_number=attempt_number,
        started_at=_STARTED,
        finished_at=_FINISHED,
        outcome=outcome,
        failure_mode=failure_mode,
        http_status=None,
        bytes_downloaded=None,
        lines_read=None,
        parquet_rows=None,
        rows_loaded=None,
        gcs_uri=None,
        bq_load_job_id=None,
        error_message=None,
    )


def test_log_outcome_success_is_info(
    caplog: pytest.LogCaptureFixture,
) -> None:
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    row = _row(
        outcome="success", trigger="schedule", attempt_number=1, failure_mode=None
    )
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO


@pytest.mark.parametrize("attempt", [1, 2])
def test_log_outcome_availability_first_two_attempts_warn(
    attempt: int, caplog: pytest.LogCaptureFixture
) -> None:
    """FM-01 availability failure on a schedule attempt 1-2 → WARNING (RUNBOOK §3.2)."""
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    row = _row(
        outcome="missing",
        trigger="schedule",
        attempt_number=attempt,
        failure_mode="FM-01",
    )
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING


def test_log_outcome_availability_third_attempt_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FM-01 availability failure on schedule attempt 3 → ERROR (RUNBOOK §3.2)."""
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    row = _row(
        outcome="missing",
        trigger="schedule",
        attempt_number=3,
        failure_mode="FM-01",
    )
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR


def test_log_outcome_availability_fourth_attempt_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FM-01: beyond 3 is still ERROR (not ever WARNING again)."""
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    row = _row(
        outcome="missing",
        trigger="schedule",
        attempt_number=4,
        failure_mode="FM-01",
    )
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR


@pytest.mark.parametrize("fm", ["FM-06", "FM-09", "FM-12"])
def test_log_outcome_content_failure_errors_on_first_attempt(
    fm: str, caplog: pytest.LogCaptureFixture
) -> None:
    """FM-06, FM-09, FM-12: content failures log ERROR on first attempt (§3.3)."""
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    row = _row(outcome="failed", trigger="schedule", attempt_number=1, failure_mode=fm)
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR


@pytest.mark.parametrize("fm", ["FM-01", "FM-06"])
def test_log_outcome_replay_failure_is_always_error(
    fm: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Any failure on trigger=replay → ERROR on first attempt (§3.3)."""
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    outcome: Outcome = "missing" if fm == "FM-01" else "failed"
    row = _row(outcome=outcome, trigger="replay", attempt_number=1, failure_mode=fm)
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR


@pytest.mark.parametrize("fm", ["FM-01", "FM-06"])
def test_log_outcome_backfill_failure_is_always_error(
    fm: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Any failure on trigger=backfill → ERROR on first attempt (§3.3)."""
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    outcome: Outcome = "missing" if fm == "FM-01" else "failed"
    row = _row(outcome=outcome, trigger="backfill", attempt_number=1, failure_mode=fm)
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR


def test_log_outcome_record_carries_structured_extras(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Each record exposes hour, trigger, attempt_number, outcome,
    failure_mode, ingest_run_id as attributes (so Cloud Logging's
    log-based alert policy can filter without parsing text).
    FM-01 covered.
    """
    logger = logging.getLogger(_TEST_LOGGER_NAME)
    row = _row(
        outcome="missing",
        trigger="schedule",
        attempt_number=3,
        failure_mode="FM-01",
    )
    with caplog.at_level(logging.DEBUG, logger=_TEST_LOGGER_NAME):
        log_outcome(row, logger)
    records = [r for r in caplog.records if r.name == _TEST_LOGGER_NAME]
    assert len(records) == 1
    rec = records[0]
    # Attributes are attached at runtime via logger.log(..., extra={...});
    # LogRecord doesn't declare them statically.
    assert rec.hour == _EVENT_HOUR  # type: ignore[attr-defined]
    assert rec.trigger == "schedule"  # type: ignore[attr-defined]
    assert rec.attempt_number == 3  # type: ignore[attr-defined]
    assert rec.outcome == "missing"  # type: ignore[attr-defined]
    assert rec.failure_mode == "FM-01"  # type: ignore[attr-defined]
    assert rec.ingest_run_id == _RUN_ID  # type: ignore[attr-defined]
