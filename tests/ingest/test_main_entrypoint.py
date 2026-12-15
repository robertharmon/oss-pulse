"""Red tests for the three pure helpers in ``osp_ingest.__main__`` (M3 PR 2).

Covers the env-var parsing, ``RunConfig`` derivation, and
``RunReport``-to-exit-code translation described in the module docstring
of ``ingest/src/osp_ingest/__main__.py``:

- ``parse_env`` reads required + optional env vars, applies the
  DECISIONS §4 naming defaults for the optional fields, and fail-fasts
  on missing / invalid values (DECISIONS §6).
- ``build_run_config`` plumbs the audit FQN through to ``RunConfig``,
  attaches the cost_model §10 labels (``component=ingest``,
  ``env=<OSP_ENV>``), and keeps ``lookback_hours`` at the
  data_contract.md §3.3 default of 24.
- ``exit_code_for_report`` returns 0 only when the *previous hour* (the
  scheduled one, always ``report.hours[-1]``) succeeded. Earlier
  retry-hour failures don't gate the exit code — the next scheduled run
  already owes them (data_contract.md §3.3).

Hand-rolled dataclasses only — no ``unittest.mock``. The stubs raise
``NotImplementedError``; value-returning calls are wrapped so the first
assertion is the thing that fails, and raise-expecting calls use
``pytest.raises`` against the stub's ``NotImplementedError`` so pytest
reports a ``DID NOT RAISE`` assertion.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from osp_ingest.__main__ import (
    EnvConfig,
    InvalidEnvVarError,
    MissingEnvVarError,
    build_run_config,
    exit_code_for_report,
    parse_env,
)
from osp_ingest.raw_ingest_audit import AuditRow
from osp_ingest.run_once import HourOutcome, RunConfig, RunReport
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import Outcome, Trigger

# ---------------------------------------------------------------------------
# Helpers that convert stub NotImplementedError into a None sentinel so the
# first assertion — a value check — fails as an AssertionError rather than
# the raise leaking out.
# ---------------------------------------------------------------------------


def _try_parse_env(env: dict[str, str]) -> EnvConfig | None:
    try:
        return parse_env(env)
    except NotImplementedError:
        return None


def _try_build_run_config(env_config: EnvConfig) -> RunConfig | None:
    try:
        return build_run_config(env_config)
    except NotImplementedError:
        return None


def _try_exit_code(report: RunReport) -> int | None:
    try:
        return exit_code_for_report(report)
    except NotImplementedError:
        return None


# ---------------------------------------------------------------------------
# Fixture builders.
# ---------------------------------------------------------------------------


def _audit_row(
    *,
    event_hour: datetime,
    outcome: Outcome = "success",
    trigger: Trigger = "schedule",
    failure_mode: str | None = None,
    attempt_number: int = 1,
) -> AuditRow:
    started = event_hour + timedelta(minutes=5)
    return AuditRow(
        ingest_run_id="run-x",
        event_hour=event_hour,
        trigger=trigger,
        attempt_number=attempt_number,
        started_at=started,
        finished_at=started + timedelta(seconds=1),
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


def _hour_outcome(
    *,
    event_hour: datetime,
    audit_row: AuditRow | None,
    exception_message: str | None = None,
    trigger: Trigger = "schedule",
) -> HourOutcome:
    return HourOutcome(
        event_hour=event_hour,
        trigger=trigger,
        audit_row=audit_row,
        exception_message=exception_message,
    )


def _run_report(hours: list[HourOutcome]) -> RunReport:
    now = datetime(2026, 12, 8, 12, 30, 0, tzinfo=UTC)
    return RunReport(
        started_at=now,
        finished_at=now + timedelta(seconds=30),
        previous_hour=hours[-1].event_hour,
        hours=hours,
    )


_PREV_HOUR = datetime(2026, 12, 8, 11, 0, 0, tzinfo=UTC)
_RETRY_HOUR = datetime(2026, 12, 8, 9, 0, 0, tzinfo=UTC)


# ===========================================================================
# parse_env
# ===========================================================================


def test_parse_env_all_vars_present_returned_verbatim() -> None:
    """Test 1 — every env var set → EnvConfig carries each value literally."""
    env = {
        "OSP_PROJECT_ID": "my-proj",
        "OSP_ENV": "dev",
        "OSP_RAW_BUCKET": "my-bucket",
        "OSP_RAW_TABLE_FQN": "my-proj.ds.raw_events",
        "OSP_AUDIT_TABLE_FQN": "my-proj.ds.audit",
    }
    result = _try_parse_env(env)
    assert result is not None
    assert result == EnvConfig(
        project_id="my-proj",
        env="dev",
        raw_bucket="my-bucket",
        raw_table_fqn="my-proj.ds.raw_events",
        audit_table_fqn="my-proj.ds.audit",
    )


@pytest.mark.parametrize(
    "env_value,expected_bucket,expected_raw_fqn,expected_audit_fqn",
    [
        (
            "dev",
            "osp-raw-events-dev",
            "p.osp_raw_dev.raw_gharchive_events",
            "p.osp_raw_dev.raw_ingest_audit",
        ),
        (
            "prod",
            "osp-raw-events-prod",
            "p.osp_raw_prod.raw_gharchive_events",
            "p.osp_raw_prod.raw_ingest_audit",
        ),
    ],
)
def test_parse_env_defaults_applied_from_decisions_s4(
    env_value: str,
    expected_bucket: str,
    expected_raw_fqn: str,
    expected_audit_fqn: str,
) -> None:
    """Test 2 — only required vars → optional fields default per DECISIONS §4."""
    env = {"OSP_PROJECT_ID": "p", "OSP_ENV": env_value}
    result = _try_parse_env(env)
    assert result is not None
    assert result.raw_bucket == expected_bucket
    assert result.raw_table_fqn == expected_raw_fqn
    assert result.audit_table_fqn == expected_audit_fqn


def test_parse_env_missing_project_id_raises() -> None:
    """Test 3a — OSP_PROJECT_ID absent → MissingEnvVarError (DECISIONS §6)."""
    env = {"OSP_ENV": "dev"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_missing_env_raises() -> None:
    """Test 3b — OSP_ENV absent → MissingEnvVarError (DECISIONS §6)."""
    env = {"OSP_PROJECT_ID": "p"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_empty_project_id_raises() -> None:
    """Test 4 — OSP_PROJECT_ID set to empty string → MissingEnvVarError.

    Fail-fast per DECISIONS §6: an empty value is not a valid project id.
    """
    env = {"OSP_PROJECT_ID": "", "OSP_ENV": "dev"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_invalid_env_value_raises() -> None:
    """Test 5 — OSP_ENV outside {"dev","prod"} → InvalidEnvVarError."""
    env = {"OSP_PROJECT_ID": "p", "OSP_ENV": "staging"}
    with pytest.raises(InvalidEnvVarError):
        parse_env(env)


def test_parse_env_override_wins_over_default() -> None:
    """Test 6 — override literal wins over the DECISIONS §4 default.

    Protects the integration test's use of throwaway table names so it
    doesn't interleave with a real scheduled run's audit history
    (module docstring).
    """
    env = {
        "OSP_PROJECT_ID": "p",
        "OSP_ENV": "dev",
        "OSP_RAW_TABLE_FQN": "custom-proj.custom_ds.custom_table",
    }
    result = _try_parse_env(env)
    assert result is not None
    assert result.raw_table_fqn == "custom-proj.custom_ds.custom_table"


# ===========================================================================
# build_run_config
# ===========================================================================


def _env_config(env: str = "dev") -> EnvConfig:
    return EnvConfig(
        project_id="p",
        env=env,
        raw_bucket=f"osp-raw-events-{env}",
        raw_table_fqn=f"p.osp_raw_{env}.raw_gharchive_events",
        audit_table_fqn=f"p.osp_raw_{env}.raw_ingest_audit",
    )


def test_build_run_config_audit_fqn_plumbed_through() -> None:
    """Test 7 — EnvConfig.audit_table_fqn flows into RunConfig verbatim."""
    env_config = EnvConfig(
        project_id="p",
        env="dev",
        raw_bucket="osp-raw-events-dev",
        raw_table_fqn="p.osp_raw_dev.raw_gharchive_events",
        audit_table_fqn="x.y.raw_ingest_audit",
    )
    result = _try_build_run_config(env_config)
    assert result is not None
    assert result.audit_table_fqn == "x.y.raw_ingest_audit"


@pytest.mark.parametrize("env_value", ["dev", "prod"])
def test_build_run_config_labels_include_component_and_env(env_value: str) -> None:
    """Test 8 — labels include component=ingest and env=<env> (cost_model §10)."""
    env_config = _env_config(env_value)
    result = _try_build_run_config(env_config)
    assert result is not None
    assert result.labels.get("component") == "ingest"
    assert result.labels.get("env") == env_value


def test_build_run_config_lookback_hours_default_is_24() -> None:
    """Test 9 — lookback_hours stays at the data_contract.md §3.3 default of 24."""
    result = _try_build_run_config(_env_config("dev"))
    assert result is not None
    assert result.lookback_hours == 24


# ===========================================================================
# exit_code_for_report
# ===========================================================================


def test_exit_code_zero_when_previous_hour_succeeded() -> None:
    """Test 10 — report.hours[-1].audit_row.outcome == 'success' → exit 0."""
    report = _run_report(
        [
            _hour_outcome(
                event_hour=_PREV_HOUR,
                audit_row=_audit_row(event_hour=_PREV_HOUR, outcome="success"),
            )
        ]
    )
    code = _try_exit_code(report)
    assert code is not None
    assert code == 0


def test_exit_code_one_when_previous_hour_missing() -> None:
    """Test 11 — previous hour outcome 'missing' (FM-01) → exit 1."""
    report = _run_report(
        [
            _hour_outcome(
                event_hour=_PREV_HOUR,
                audit_row=_audit_row(
                    event_hour=_PREV_HOUR, outcome="missing", failure_mode="FM-01"
                ),
            )
        ]
    )
    code = _try_exit_code(report)
    assert code is not None
    assert code == 1


def test_exit_code_one_when_previous_hour_failed() -> None:
    """Test 12 — previous hour outcome 'failed' → exit 1."""
    report = _run_report(
        [
            _hour_outcome(
                event_hour=_PREV_HOUR,
                audit_row=_audit_row(
                    event_hour=_PREV_HOUR, outcome="failed", failure_mode="FM-03"
                ),
            )
        ]
    )
    code = _try_exit_code(report)
    assert code is not None
    assert code == 1


def test_exit_code_one_when_previous_hour_crashed_no_audit_row() -> None:
    """Test 13 — FM-18 pipeline crash, audit_row is None → exit 1.

    data_contract.md §4.6: FM-18 is "the attempt leaves no audit row".
    The exit-code translator must not read ``.outcome`` off ``None`` — it
    must treat a None audit_row as a non-success for the previous hour.
    """
    report = _run_report(
        [
            _hour_outcome(
                event_hour=_PREV_HOUR,
                audit_row=None,
                exception_message="pipeline crash: RuntimeError(...)",
            )
        ]
    )
    code = _try_exit_code(report)
    assert code is not None
    assert code == 1


def test_exit_code_zero_when_retry_failed_but_previous_hour_succeeded() -> None:
    """Test 14 — an earlier retry-hour failure does NOT gate the exit code.

    data_contract.md §3.3: scheduled runs retry the window; the exit
    code tracks the *scheduled* hour (``report.hours[-1]``), not the
    retries. A retry that failed is already owed by the next scheduled
    run — failing this run as well would double-page.
    """
    report = _run_report(
        [
            _hour_outcome(
                event_hour=_RETRY_HOUR,
                audit_row=_audit_row(
                    event_hour=_RETRY_HOUR, outcome="failed", failure_mode="FM-03"
                ),
            ),
            _hour_outcome(
                event_hour=_PREV_HOUR,
                audit_row=_audit_row(event_hour=_PREV_HOUR, outcome="success"),
            ),
        ]
    )
    code = _try_exit_code(report)
    assert code is not None
    assert code == 0
