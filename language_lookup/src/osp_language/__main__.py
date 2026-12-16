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

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from osp_language.run_once import RunConfig, RunReport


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


def parse_env(env_mapping: Mapping[str, str]) -> EnvConfig:
    """Read env vars into an ``EnvConfig``, applying DECISIONS §4
    defaults for the optional FQNs.

    Required: ``OSP_PROJECT_ID``, ``OSP_ENV`` in ``{"dev", "prod"}``,
    ``OSP_GITHUB_TOKEN``. Raises ``MissingEnvVarError`` for an unset
    or empty required var, ``InvalidEnvVarError`` for a bad
    ``OSP_ENV`` value.
    """
    raise NotImplementedError


def build_run_config(env_config: EnvConfig) -> RunConfig:
    """Build the orchestrator's ``RunConfig`` from an ``EnvConfig``.

    Labels follow cost_model §10: ``component=language`` and
    ``env=<OSP_ENV>``. Lookback stays at the ADR 0006 §3 default of
    90 days.
    """
    raise NotImplementedError


def exit_code_for_report(report: RunReport) -> int:
    """Translate a ``RunReport`` into a Cloud Run exit code.

    Returns ``0`` when ``report.outcome`` is ``"success"`` or
    ``"no_candidates"`` — both are valid completions. Any other
    outcome returns ``1``. Transport exceptions don't reach this
    function (they propagate out of ``main()`` per DECISIONS §6).
    """
    raise NotImplementedError


def main(
    env_mapping: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> int:
    """Open the real GCP + HTTP clients, build the adapters,
    ``run_language_once``, return the exit code.

    ``env_mapping`` defaults to ``os.environ``; ``now`` defaults to
    ``datetime.now(UTC)``. Both are injectable so the integration test
    can pin them without monkey-patching.
    """
    raise NotImplementedError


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
