"""Cloud Run jobs entrypoint: ``python -m osp_ingest``.

Reads config from the process environment, opens
``google.cloud.storage.Client`` and ``google.cloud.bigquery.Client`` in
``with`` blocks (DECISIONS §7), builds the orchestrator adapters, calls
``run_once``, and exits non-zero when the previous scheduled hour did
not succeed. Retry hours that fail don't fail the run — they're already
counted in the next scheduled invocation's retry set.

**Env-var surface** (first use in the repo; Terraform's
``cloud_run_jobs.tf`` leaves the env block to ``--source`` deploys):

Required:
  ``OSP_PROJECT_ID`` — BigQuery project (dev or prod).
  ``OSP_ENV``        — ``dev`` or ``prod``. Feeds the ``env`` label
                       (cost_model §10) and the default FQN derivation.

Optional (defaults from DECISIONS §4 naming):
  ``OSP_RAW_BUCKET``        — default ``osp-raw-events-<env>``.
  ``OSP_RAW_TABLE_FQN``     — default
                              ``<project>.osp_raw_<env>.raw_gharchive_events``.
  ``OSP_AUDIT_TABLE_FQN``   — default
                              ``<project>.osp_raw_<env>.raw_ingest_audit``.

The optional overrides exist so the integration test under
``tests/integration/`` can target throwaway tables without interleaving
with a real scheduled run's audit history.

Spec:
- ADR 0003 (ingest as Cloud Run jobs; max_retries=0; 15 min timeout).
- DECISIONS §4 (naming), §7 (resource management), §10 (deploy via
  ``gcloud run jobs deploy --source``).
- cost_model §10 (``component`` + ``env`` labels on every billable op).
- roadmap.md M3 (``main()`` wiring; integration test against dev BQ).
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from osp_ingest.run_once import RunConfig, RunReport


class MissingEnvVarError(RuntimeError):
    """A required env var is unset or empty. Fail-fast per DECISIONS §6:
    a misconfigured deploy crashes loudly, Cloud Logging alerts, the
    author fixes and re-deploys.
    """


class InvalidEnvVarError(RuntimeError):
    """A required env var is set but holds an unsupported value (e.g.
    ``OSP_ENV`` outside the ``{"dev", "prod"}`` set).
    """


@dataclass(frozen=True)
class EnvConfig:
    """Parsed, validated env-var surface.

    Separates "read and validate the environment" (``parse_env``) from
    "derive a ``RunConfig``" (``build_run_config``) so each is pure and
    unit-testable without touching the process environment.
    """

    project_id: str
    env: str
    raw_bucket: str
    raw_table_fqn: str
    audit_table_fqn: str


def parse_env(env_mapping: Mapping[str, str]) -> EnvConfig:
    """Read env vars into an ``EnvConfig``, applying DECISIONS §4
    defaults for the optional FQNs and bucket.

    Required:
    - ``OSP_PROJECT_ID``
    - ``OSP_ENV`` in ``{"dev", "prod"}``

    Raises ``MissingEnvVarError`` for an unset or empty required var,
    ``InvalidEnvVarError`` for a bad ``OSP_ENV`` value.
    """
    raise NotImplementedError


def build_run_config(env_config: EnvConfig) -> RunConfig:
    """Build the orchestrator's ``RunConfig`` from an ``EnvConfig``.

    Labels follow cost_model §10: ``component=ingest`` and
    ``env=<OSP_ENV>``. Lookback stays at the contract-§3.3 default
    of 24 hours.
    """
    raise NotImplementedError


def exit_code_for_report(report: RunReport) -> int:
    """Translate a ``RunReport`` into a Cloud Run exit code.

    Returns ``0`` when the previous hour's outcome was ``success``
    (the "did I do my hourly job" signal; retry hours don't gate this
    — they're already owed on the next run per contract §3.3). Returns
    ``1`` otherwise: missing, failed, FM-18 pipeline crash, or an
    ``append_audit_row`` exception whose outcome is ``None``.
    """
    raise NotImplementedError


def main(
    env_mapping: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> int:
    """Open the real GCP clients, build the adapters, run_once, return
    the exit code.

    ``env_mapping`` defaults to ``os.environ``; ``now`` defaults to
    ``datetime.now(UTC)``. Both are injectable so the integration test
    can pin them without monkey-patching.
    """
    raise NotImplementedError


if __name__ == "__main__":  # pragma: no cover — invoked by `python -m osp_ingest`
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
