"""Cloud Run jobs entrypoint: ``python -m osp_ingest``.

Reads config from the process environment, opens
``google.cloud.bigquery.Client`` in a ``with`` block (DECISIONS §7),
constructs ``google.cloud.storage.Client`` bare (the SDK's client is
not a context manager and has no ``close`` — GC cleans the urllib3
pool), builds the orchestrator adapters, calls ``run_once``, and
exits non-zero when the previous scheduled hour did not succeed.
Retry hours that fail don't fail the run — they're already counted
in the next scheduled invocation's retry set.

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

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from google.cloud import bigquery, storage

from osp_ingest.bq_adapter import BigQueryAdapter
from osp_ingest.run_once import RunConfig, RunReport, run_once
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    IngestResult,
    Trigger,
    ingest_hour,
)
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result, load_hour

_VALID_ENVS: frozenset[str] = frozenset({"dev", "prod"})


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


def _required(env_mapping: Mapping[str, str], name: str) -> str:
    value = env_mapping.get(name, "")
    if not value:
        raise MissingEnvVarError(f"{name} is required but unset or empty")
    return value


def parse_env(env_mapping: Mapping[str, str]) -> EnvConfig:
    """Read env vars into an ``EnvConfig``, applying DECISIONS §4
    defaults for the optional FQNs and bucket.

    Required:
    - ``OSP_PROJECT_ID``
    - ``OSP_ENV`` in ``{"dev", "prod"}``

    Raises ``MissingEnvVarError`` for an unset or empty required var,
    ``InvalidEnvVarError`` for a bad ``OSP_ENV`` value.
    """
    project_id = _required(env_mapping, "OSP_PROJECT_ID")
    env = _required(env_mapping, "OSP_ENV")
    if env not in _VALID_ENVS:
        raise InvalidEnvVarError(
            f"OSP_ENV must be one of {sorted(_VALID_ENVS)}, got {env!r}"
        )

    raw_bucket = env_mapping.get("OSP_RAW_BUCKET") or f"osp-raw-events-{env}"
    raw_table_fqn = (
        env_mapping.get("OSP_RAW_TABLE_FQN")
        or f"{project_id}.osp_raw_{env}.raw_gharchive_events"
    )
    audit_table_fqn = (
        env_mapping.get("OSP_AUDIT_TABLE_FQN")
        or f"{project_id}.osp_raw_{env}.raw_ingest_audit"
    )
    return EnvConfig(
        project_id=project_id,
        env=env,
        raw_bucket=raw_bucket,
        raw_table_fqn=raw_table_fqn,
        audit_table_fqn=audit_table_fqn,
    )


def build_run_config(env_config: EnvConfig) -> RunConfig:
    """Build the orchestrator's ``RunConfig`` from an ``EnvConfig``.

    Labels follow cost_model §10: ``component=ingest`` and
    ``env=<OSP_ENV>``. Lookback stays at the contract-§3.3 default
    of 24 hours.
    """
    return RunConfig(
        audit_table_fqn=env_config.audit_table_fqn,
        labels={"component": "ingest", "env": env_config.env},
        lookback_hours=24,
    )


def exit_code_for_report(report: RunReport) -> int:
    """Translate a ``RunReport`` into a Cloud Run exit code.

    Returns ``0`` when the previous hour's outcome was ``success``
    (the "did I do my hourly job" signal; retry hours don't gate this
    — they're already owed on the next run per contract §3.3). Returns
    ``1`` otherwise: missing, failed, FM-18 pipeline crash (audit_row
    is None per contract §4.6), or any other non-success state.
    """
    last = report.hours[-1]
    if last.audit_row is not None and last.audit_row.outcome == "success":
        return 0
    return 1


def main(
    env_mapping: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> int:
    """Open the real GCP clients, build the adapters, run_once, return
    the exit code.

    ``env_mapping`` defaults to ``os.environ``; ``now`` defaults to
    ``datetime.now(UTC)``. Both are injectable so the integration test
    can pin them without monkey-patching.

    ``google.cloud.storage.Client`` does not implement the context
    manager protocol and has no ``close`` — it's constructed bare and
    relies on GC to clean up the underlying urllib3 pool.
    ``google.cloud.bigquery.Client`` is context-managed per DECISIONS §7.
    """
    env_map = env_mapping if env_mapping is not None else os.environ
    at = now if now is not None else datetime.now(UTC)

    env_config = parse_env(env_map)
    run_config = build_run_config(env_config)

    storage_client = storage.Client(project=env_config.project_id)
    with bigquery.Client(project=env_config.project_id) as bq_client:
        adapter = BigQueryAdapter(bq_client)

        def ingest_fn(*, hour: str, trigger: Trigger) -> IngestResult:
            return ingest_hour(
                hour,
                gcs_client=storage_client,
                bucket_name=env_config.raw_bucket,
                trigger=trigger,
            )

        def load_fn(*, s1_result: IngestResult) -> S2Result:
            # Only called when s1_result.outcome == "success", which
            # pins parquet_rows / gcs_uri to non-None per s1's contract.
            # Narrow for mypy with a fail-fast raise (DECISIONS §6) in
            # case run_once's gating ever drifts.
            if s1_result.parquet_rows is None or s1_result.gcs_uri is None:
                raise RuntimeError(
                    "load_fn invoked with a non-success IngestResult: "
                    f"outcome={s1_result.outcome!r}"
                )
            return load_hour(
                gcs_uri=s1_result.gcs_uri,
                expected_hour=s1_result.expected_hour,
                ingest_run_id=s1_result.ingest_run_id,
                parquet_rows=s1_result.parquet_rows,
                raw_table_fqn=env_config.raw_table_fqn,
                bq_client=adapter,
                now=at,
                labels=run_config.labels,
            )

        report = run_once(
            now=at,
            config=run_config,
            ingest_fn=ingest_fn,
            load_fn=load_fn,
            audit_client=adapter,
        )

    return exit_code_for_report(report)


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
