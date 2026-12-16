"""Red tests for the three pure helpers in ``osp_language.__main__`` (M4 PR).

Covers ``parse_env`` / ``build_run_config`` / ``exit_code_for_report`` for the
weekly language-lookup Cloud Run job:

- ``parse_env`` reads required + optional env vars, applies the DECISIONS §4
  naming defaults for the optional FQNs (and ``osp-language/0.1`` for the
  User-Agent), and fail-fasts on missing / invalid values (DECISIONS §6).
- ``build_run_config`` plumbs the FQNs through to ``RunConfig``, attaches
  cost_model §10 labels (``component=language``, ``env=<OSP_ENV>``), and keeps
  ``cutoff_days`` at the ADR 0006 §3 default of 90.
- ``exit_code_for_report`` returns 0 for both valid completions — ``"success"``
  and ``"no_candidates"`` — since both are normal (module docstring; ADR 0006).

Hand-rolled dataclasses only — no ``unittest.mock``. Stubs raise
``NotImplementedError``; value-returning calls are wrapped so the first
assertion is the thing that fails, and raise-expecting calls use
``pytest.raises`` against the stub so pytest reports ``DID NOT RAISE``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from osp_language.__main__ import (
    EnvConfig,
    InvalidEnvVarError,
    MissingEnvVarError,
    build_run_config,
    exit_code_for_report,
    parse_env,
)
from osp_language.run_once import RunConfig, RunReport

# ---------------------------------------------------------------------------
# NotImplementedError → None sentinel wrappers.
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


def _env_config(env: str = "dev") -> EnvConfig:
    return EnvConfig(
        project_id="p",
        env=env,
        github_token="ghp_test",  # noqa: S106 — test token
        user_agent="osp-language/0.1",
        source_fqn=f"p.osp_analytics_{env}.fct_events",
        cache_fqn=f"p.osp_analytics_{env}.repo_primary_language",
        staging_fqn=f"p.osp_analytics_{env}.repo_primary_language__staging",
    )


def _run_report(outcome: str) -> RunReport:
    now = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)
    return RunReport(
        outcome=outcome,  # type: ignore[arg-type]
        repos_attempted=0,
        repos_cached=0,
        repos_skipped=0,
        merged_row_count=0,
        started_at=now,
        finished_at=now + timedelta(seconds=30),
    )


# ===========================================================================
# parse_env
# ===========================================================================


@pytest.mark.parametrize(
    "env_value,expected_source,expected_cache,expected_staging",
    [
        (
            "dev",
            "p.osp_analytics_dev.fct_events",
            "p.osp_analytics_dev.repo_primary_language",
            "p.osp_analytics_dev.repo_primary_language__staging",
        ),
        (
            "prod",
            "p.osp_analytics_prod.fct_events",
            "p.osp_analytics_prod.repo_primary_language",
            "p.osp_analytics_prod.repo_primary_language__staging",
        ),
    ],
)
def test_parse_env_defaults_applied_from_decisions_s4(
    env_value: str,
    expected_source: str,
    expected_cache: str,
    expected_staging: str,
) -> None:
    """Test 1 — required vars only → optional fields default per DECISIONS §4
    and the ``osp-language/0.1`` User-Agent default. Parametrized for dev/prod.
    """
    env = {
        "OSP_PROJECT_ID": "p",
        "OSP_ENV": env_value,
        "OSP_GITHUB_TOKEN": "ghp_test",
    }
    result = _try_parse_env(env)
    assert result is not None
    assert result == EnvConfig(
        project_id="p",
        env=env_value,
        github_token="ghp_test",  # noqa: S106 — test token
        user_agent="osp-language/0.1",
        source_fqn=expected_source,
        cache_fqn=expected_cache,
        staging_fqn=expected_staging,
    )


def test_parse_env_missing_project_id_raises() -> None:
    """Test 2a — OSP_PROJECT_ID absent → MissingEnvVarError (DECISIONS §6)."""
    env = {"OSP_ENV": "dev", "OSP_GITHUB_TOKEN": "ghp_test"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_missing_env_raises() -> None:
    """Test 2b — OSP_ENV absent → MissingEnvVarError (DECISIONS §6)."""
    env = {"OSP_PROJECT_ID": "p", "OSP_GITHUB_TOKEN": "ghp_test"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_missing_github_token_raises() -> None:
    """Test 2c — OSP_GITHUB_TOKEN absent → MissingEnvVarError (ADR 0006 §6)."""
    env = {"OSP_PROJECT_ID": "p", "OSP_ENV": "dev"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_empty_project_id_raises() -> None:
    """Test 3a — OSP_PROJECT_ID set to empty string → MissingEnvVarError."""
    env = {"OSP_PROJECT_ID": "", "OSP_ENV": "dev", "OSP_GITHUB_TOKEN": "ghp_test"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_empty_env_raises() -> None:
    """Test 3b — OSP_ENV set to empty string → MissingEnvVarError."""
    env = {"OSP_PROJECT_ID": "p", "OSP_ENV": "", "OSP_GITHUB_TOKEN": "ghp_test"}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_empty_github_token_raises() -> None:
    """Test 3c — OSP_GITHUB_TOKEN set to empty string → MissingEnvVarError."""
    env = {"OSP_PROJECT_ID": "p", "OSP_ENV": "dev", "OSP_GITHUB_TOKEN": ""}
    with pytest.raises(MissingEnvVarError):
        parse_env(env)


def test_parse_env_invalid_env_value_raises() -> None:
    """Test 4 — OSP_ENV outside {"dev","prod"} → InvalidEnvVarError."""
    env = {
        "OSP_PROJECT_ID": "p",
        "OSP_ENV": "staging",
        "OSP_GITHUB_TOKEN": "ghp_test",
    }
    with pytest.raises(InvalidEnvVarError):
        parse_env(env)


def test_parse_env_source_table_override_wins_over_default() -> None:
    """Test 5a — OSP_SOURCE_TABLE_FQN override wins over DECISIONS §4 default."""
    env = {
        "OSP_PROJECT_ID": "p",
        "OSP_ENV": "dev",
        "OSP_GITHUB_TOKEN": "ghp_test",
        "OSP_SOURCE_TABLE_FQN": "custom.ds.fct_events",
    }
    result = _try_parse_env(env)
    assert result is not None
    assert result.source_fqn == "custom.ds.fct_events"


def test_parse_env_cache_table_override_wins_over_default() -> None:
    """Test 5b — OSP_CACHE_TABLE_FQN override wins over DECISIONS §4 default."""
    env = {
        "OSP_PROJECT_ID": "p",
        "OSP_ENV": "dev",
        "OSP_GITHUB_TOKEN": "ghp_test",
        "OSP_CACHE_TABLE_FQN": "custom.ds.cache",
    }
    result = _try_parse_env(env)
    assert result is not None
    assert result.cache_fqn == "custom.ds.cache"


def test_parse_env_staging_table_override_wins_over_default() -> None:
    """Test 5c — OSP_STAGING_TABLE_FQN override wins over DECISIONS §4 default."""
    env = {
        "OSP_PROJECT_ID": "p",
        "OSP_ENV": "dev",
        "OSP_GITHUB_TOKEN": "ghp_test",
        "OSP_STAGING_TABLE_FQN": "custom.ds.stg",
    }
    result = _try_parse_env(env)
    assert result is not None
    assert result.staging_fqn == "custom.ds.stg"


def test_parse_env_user_agent_override_wins_over_default() -> None:
    """Test 5d — OSP_USER_AGENT override wins over the ``osp-language/0.1`` default."""
    env = {
        "OSP_PROJECT_ID": "p",
        "OSP_ENV": "dev",
        "OSP_GITHUB_TOKEN": "ghp_test",
        "OSP_USER_AGENT": "custom-ua/0.1",
    }
    result = _try_parse_env(env)
    assert result is not None
    assert result.user_agent == "custom-ua/0.1"


# ===========================================================================
# build_run_config
# ===========================================================================


def test_build_run_config_fqns_plumbed_through() -> None:
    """Test 6 — EnvConfig.{source,cache,staging}_fqn flow verbatim into RunConfig."""
    env_config = EnvConfig(
        project_id="p",
        env="dev",
        github_token="ghp_test",  # noqa: S106 — test token
        user_agent="osp-language/0.1",
        source_fqn="x.y.fct",
        cache_fqn="x.y.cache",
        staging_fqn="x.y.stg",
    )
    result = _try_build_run_config(env_config)
    assert result is not None
    assert result.source_fqn == "x.y.fct"
    assert result.cache_fqn == "x.y.cache"
    assert result.staging_fqn == "x.y.stg"


@pytest.mark.parametrize("env_value", ["dev", "prod"])
def test_build_run_config_labels_include_component_and_env(env_value: str) -> None:
    """Test 7 — labels include component=language and env=<env> (cost_model §10)."""
    env_config = _env_config(env_value)
    result = _try_build_run_config(env_config)
    assert result is not None
    assert result.labels.get("component") == "language"
    assert result.labels.get("env") == env_value


def test_build_run_config_cutoff_days_default_is_90() -> None:
    """Test 8 — cutoff_days stays at the ADR 0006 §3 default of 90."""
    result = _try_build_run_config(_env_config("dev"))
    assert result is not None
    assert result.cutoff_days == 90


# ===========================================================================
# exit_code_for_report
# ===========================================================================


def test_exit_code_zero_when_outcome_success() -> None:
    """Test 9 — report.outcome == 'success' → exit 0 (normal completion)."""
    code = _try_exit_code(_run_report("success"))
    assert code is not None
    assert code == 0


def test_exit_code_zero_when_outcome_no_candidates() -> None:
    """Test 10 — report.outcome == 'no_candidates' → exit 0.

    Both outcomes are valid completions (module docstring); no_candidates
    means the 90-day repo set was empty, which is not a failure.
    """
    code = _try_exit_code(_run_report("no_candidates"))
    assert code is not None
    assert code == 0


def test_exit_code_zero_when_outcome_timed_out() -> None:
    """Test 11 — report.outcome == 'timed_out' → exit 0.

    The task-timeout break (ADR 0006 §3 step 4) is a designed path, not
    a failure: the orchestrator stops fetching with ~5 minutes of task
    budget left, flushes the staging load + swap + drop, and logs the
    unreached count. Cloud Run should see a clean exit so the job is
    marked successful and next week's run picks up the remainder.
    """
    code = _try_exit_code(_run_report("timed_out"))
    assert code is not None
    assert code == 0


def test_exit_code_zero_when_outcome_rate_limited() -> None:
    """Test 12 — report.outcome == 'rate_limited' → exit 0.

    ADR 0006 §5 FM-16 "Per-repo 429 (secondary)" says: "after 3
    consecutive, exit cleanly. Log WARNING. No alert." A WARNING log
    plus a zero exit code is the shape that satisfies "no alert" — a
    non-zero exit makes Cloud Run surface the job as failed.
    """
    code = _try_exit_code(_run_report("rate_limited"))
    assert code is not None
    assert code == 0
