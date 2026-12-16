"""Cloud Run jobs entrypoint: ``python -m osp_language``.

Reads config from the process environment, opens a
``google.cloud.bigquery.Client`` in a ``with`` block (DECISIONS §7),
builds a ``BigQueryAdapter`` + an ``HttpGitHubFetcher``, calls
``run_language_once``, and returns an exit code. A normal
``RunReport`` (``outcome`` in ``{"success", "no_candidates"}``) exits
0; an exception propagates out (Cloud Run surfaces it as an ERROR log
per DECISIONS §6 fail-fast).

**Env-var surface** (first use in the language-lookup package;
``terraform/cloud_run_jobs.tf`` leaves the env block to ``--source``
deploys):

Required:
  ``OSP_PROJECT_ID``        — BigQuery project (dev or prod).
  ``OSP_ENV``               — ``dev`` or ``prod``. Feeds the ``env``
                              label and FQN derivation.
  ``OSP_GITHUB_TOKEN``      — GitHub REST token. In prod, Cloud Run
                              injects it from Secret Manager
                              (``osp_github_token``, security.md
                              §3.2); no SDK call needed here.

Optional (defaults from DECISIONS §4 naming):
  ``OSP_SOURCE_TABLE_FQN``  — default
                              ``<project>.osp_analytics_<env>.fct_events``.
  ``OSP_CACHE_TABLE_FQN``   — default
                              ``<project>.osp_analytics_<env>.repo_primary_language``.
  ``OSP_STAGING_TABLE_FQN`` — default
                              ``<project>.osp_analytics_<env>.repo_primary_language__staging``.
  ``OSP_USER_AGENT``        — default ``osp-language/0.1``.

The overrides exist so the (future) integration test under
``tests/integration/`` can target throwaway tables without colliding
with a real scheduled run.

Spec:
- ADR 0003 (Cloud Run jobs shape; this job matches the three-job plan),
  ADR 0006 (language lookup), DECISIONS §4 (naming), §6 (fail-fast),
  §7 (resource management), §10 (deploy via ``gcloud run jobs deploy
  --source``), cost_model §10 (labels).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from google.cloud import bigquery

from osp_language.bq_io import BigQueryAdapter
from osp_language.clock import SystemClock
from osp_language.http_fetcher import HttpGitHubFetcher
from osp_language.run_once import (
    Clock,
    GitHubFetcher,
    RunConfig,
    RunReport,
    run_language_once,
)


class MissingEnvVarError(RuntimeError):
    """A required env var is unset or empty. Fail-fast per DECISIONS §6."""


class InvalidEnvVarError(RuntimeError):
    """A required env var is set but holds an unsupported value (e.g.
    ``OSP_ENV`` outside ``{"dev", "prod"}``).
    """


_VALID_ENVS: frozenset[str] = frozenset({"dev", "prod"})
_DEFAULT_USER_AGENT = "osp-language/0.1"


@dataclass(frozen=True)
class EnvConfig:
    """Parsed, validated env-var surface. Separates "read environment"
    (``parse_env``) from "derive a ``RunConfig``" (``build_run_config``)
    so each stays pure and unit-testable.
    """

    project_id: str
    env: str
    github_token: str
    user_agent: str
    source_fqn: str
    cache_fqn: str
    staging_fqn: str


def _required(env_mapping: Mapping[str, str], name: str) -> str:
    value = env_mapping.get(name, "")
    if not value:
        raise MissingEnvVarError(f"{name} is required but unset or empty")
    return value


def parse_env(env_mapping: Mapping[str, str]) -> EnvConfig:
    """Read env vars into an ``EnvConfig``, applying DECISIONS §4
    defaults for the optional FQNs.

    Required: ``OSP_PROJECT_ID``, ``OSP_ENV`` in ``{"dev", "prod"}``,
    ``OSP_GITHUB_TOKEN``. Raises ``MissingEnvVarError`` for an unset
    or empty required var, ``InvalidEnvVarError`` for a bad
    ``OSP_ENV`` value.
    """
    project_id = _required(env_mapping, "OSP_PROJECT_ID")
    env = _required(env_mapping, "OSP_ENV")
    if env not in _VALID_ENVS:
        raise InvalidEnvVarError(
            f"OSP_ENV must be one of {sorted(_VALID_ENVS)}, got {env!r}"
        )
    github_token = _required(env_mapping, "OSP_GITHUB_TOKEN")

    user_agent = env_mapping.get("OSP_USER_AGENT") or _DEFAULT_USER_AGENT
    source_fqn = (
        env_mapping.get("OSP_SOURCE_TABLE_FQN")
        or f"{project_id}.osp_analytics_{env}.fct_events"
    )
    cache_fqn = (
        env_mapping.get("OSP_CACHE_TABLE_FQN")
        or f"{project_id}.osp_analytics_{env}.repo_primary_language"
    )
    staging_fqn = (
        env_mapping.get("OSP_STAGING_TABLE_FQN")
        or f"{project_id}.osp_analytics_{env}.repo_primary_language__staging"
    )
    return EnvConfig(
        project_id=project_id,
        env=env,
        github_token=github_token,
        user_agent=user_agent,
        source_fqn=source_fqn,
        cache_fqn=cache_fqn,
        staging_fqn=staging_fqn,
    )


def build_run_config(env_config: EnvConfig) -> RunConfig:
    """Build the orchestrator's ``RunConfig`` from an ``EnvConfig``.

    Labels follow cost_model §10: ``component=language`` and
    ``env=<OSP_ENV>``. Lookback stays at the ADR 0006 §3 default of
    90 days.
    """
    return RunConfig(
        source_fqn=env_config.source_fqn,
        cache_fqn=env_config.cache_fqn,
        staging_fqn=env_config.staging_fqn,
        labels={"component": "language", "env": env_config.env},
        cutoff_days=90,
    )


def exit_code_for_report(report: RunReport) -> int:
    """Translate a ``RunReport`` into a Cloud Run exit code.

    Returns ``0`` for every normal completion outcome:

    - ``"success"`` — every prioritized repo fetched.
    - ``"no_candidates"`` — the 90-day repo set was empty.
    - ``"timed_out"`` — the task-timeout grace was hit; the swap still
      ran so untouched existing rows carried forward. ADR 0006 §3 step
      4 designs this path; next week's run picks up the pending set.
    - ``"rate_limited"`` — three consecutive 429s broke the fetch loop;
      the swap still ran. ADR 0006 §5 FM-16 classifies this as "No
      alert" — Cloud Run exits clean.

    Any other outcome returns ``1``. Transport exceptions don't reach
    this function (they propagate out of ``main()`` per DECISIONS §6).
    """
    if report.outcome in {"success", "no_candidates", "timed_out", "rate_limited"}:
        return 0
    return 1


def main(
    env_mapping: Mapping[str, str] | None = None,
    now: datetime | None = None,
    github_fetcher: GitHubFetcher | None = None,
    clock: Clock | None = None,
) -> int:
    """Open the real GCP + HTTP clients, build the adapters,
    ``run_language_once``, return the exit code.

    ``env_mapping`` defaults to ``os.environ``; ``now`` defaults to
    ``datetime.now(UTC)``; ``github_fetcher`` defaults to an
    ``HttpGitHubFetcher`` built from the token in env; ``clock``
    defaults to ``SystemClock()`` so the orchestrator honors ADR 0006's
    pacing, task-timeout break, and 429 bailout in prod. All four are
    injectable so the integration test can pin them without
    monkey-patching — ADR 0006 §7's "recorded responses only" rule
    means the dev-BQ integration test substitutes a fixture-backed
    fetcher instead of hitting live GitHub, and a zero-delay fake
    clock so recorded runs finish in milliseconds.
    """
    env_map = env_mapping if env_mapping is not None else os.environ
    at = now if now is not None else datetime.now(UTC)

    env_config = parse_env(env_map)
    run_config = build_run_config(env_config)

    fetcher: GitHubFetcher = github_fetcher or HttpGitHubFetcher(
        token=env_config.github_token, user_agent=env_config.user_agent
    )
    run_clock: Clock = clock if clock is not None else SystemClock()

    with bigquery.Client(project=env_config.project_id) as bq_client:
        adapter = BigQueryAdapter(bq_client)
        report = run_language_once(
            now=at,
            config=run_config,
            bq_client=adapter,
            github_fetcher=fetcher,
            clock=run_clock,
        )

    return exit_code_for_report(report)


if __name__ == "__main__":  # pragma: no cover — invoked by `python -m osp_language`
    sys.exit(main())


__all__ = [
    "EnvConfig",
    "InvalidEnvVarError",
    "MissingEnvVarError",
    "build_run_config",
    "exit_code_for_report",
    "main",
    "parse_env",
]
