"""One scheduled ingest run: previous hour + retries of the 24-hour window.

Each Cloud Run jobs execution calls ``run_once`` once. It:

1. Figures out the hour set: ``previous_hour(now)`` plus every hour from
   the preceding ``lookback_hours`` that ``hours_to_retry`` flags as still
   owed (data_contract.md §3.3).
2. For each hour, in chronological order (oldest retry first, the
   previous hour last — the daily build then sees the smallest catch-up
   window on a time-limited run):
   a. ``audit_client.fetch_prior_attempts`` to count prior attempts for
      that hour.
   b. ``ingest_fn`` (s1) — fetch + validate + Parquet + upload.
   c. If s1 succeeded, ``load_fn`` (s2) — BigQuery load into raw.
   d. ``assemble_audit_row`` to merge s1 + s2 into one ``AuditRow``.
   e. ``audit_client.append_audit_row`` to persist it.
   f. ``log_outcome`` to emit the WARNING/WARNING/ERROR line per
      RUNBOOK §3.2.
3. Returns a ``RunReport`` — one ``HourOutcome`` per attempted hour.

**Per-hour error isolation.** An unexpected exception from any of s1,
s2, the audit append, or the priors fetch is caught, mapped to FM-18
(RUNBOOK §3.4 — pipeline crash), logged ERROR, and recorded in the
report; the loop continues. Rationale: a scheduled run is responsible
for the *schedule*, not for every hour landing. A single bad hour
should not swallow the other 24 retries. The Cloud Run job's exit code
still reflects whether the previous hour landed (the "did I do my
hourly job" signal); the retry queue carries everything else.

This module is pure w.r.t. its dependencies: every I/O surface arrives
as a callable or a Protocol so tests can drive the orchestrator with
hand-rolled fakes. The real-client wiring — opening
``google.cloud.storage.Client`` and ``google.cloud.bigquery.Client`` in
``with`` blocks per DECISIONS §7, adapting them to ``ingest_fn`` /
``load_fn`` / ``AuditBQClient``, reading env-var config — lands in a
follow-up PR as ``main()``.

Spec:
- data_contract.md §3.3 (retry rule; availability vs content)
- data_contract.md §4.5 (``raw_ingest_audit`` grain + columns)
- RUNBOOK §3.2 (missing-hour log routing) and §3.4 (pipeline crash)
- ADR 0003 (ingest + build as Cloud Run jobs)
- roadmap.md M3 (orchestrator bullet — hour-loop retry → s1 → s2 →
  audit-append chain)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from osp_ingest.raw_ingest_audit import AuditBQClient, AuditRow
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import IngestResult, Trigger
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result


class IngestFn(Protocol):
    """s1 entry: fetch + validate + Parquet + upload for one hour.

    The real implementation adapts
    ``s1_gharchive_hour_to_gcs_parquet.ingest_hour`` — it takes an
    opened ``storage.Client`` plus a bucket name and returns an
    ``IngestResult``. This Protocol narrows that signature to the two
    inputs the orchestrator varies per hour (``hour`` string and
    ``trigger``), so the owner of the ``storage.Client`` and bucket
    lives in ``main()``, not here.
    """

    def __call__(self, *, hour: str, trigger: Trigger) -> IngestResult: ...


class LoadFn(Protocol):
    """s2 entry: load one s1-produced Parquet into raw.

    The real implementation adapts
    ``s2_gharchive_gcs_parquet_to_bq_raw.load_hour`` — it takes the
    ``IngestResult`` plus the raw-table FQN and labels and returns an
    ``S2Result``. This Protocol is the orchestrator-side view.
    """

    def __call__(self, *, s1_result: IngestResult) -> S2Result: ...


@dataclass(frozen=True)
class RunConfig:
    """Static, per-run config.

    - ``audit_table_fqn``: the ``raw_ingest_audit`` FQN this run writes
      to (``project.dataset.raw_ingest_audit``).
    - ``labels``: BigQuery load-job labels from cost_model.md §10; passed
      through to ``AuditBQClient.append_audit_row`` and forwarded by
      ``load_fn`` to the raw load job.
    - ``lookback_hours``: size of the retry window
      (data_contract.md §3.3 says 24). Default 24; tests override.
    - ``hour_format``: the project-standard ``YYYY-MM-DD-HH`` hour
      string s1 expects. Not yet parameterized — kept here so a future
      backfill entrypoint can reuse this module.
    """

    audit_table_fqn: str
    labels: dict[str, str]
    lookback_hours: int = 24


@dataclass(frozen=True)
class HourOutcome:
    """One hour's result in this run's report.

    ``audit_row`` is the row that was appended (or ``None`` when the
    append itself failed — the report-level ``error_message`` says
    which failure). ``exception_message`` is set only when the
    orchestrator caught an unexpected exception (FM-18 territory); for
    normal success / content-failure / availability-failure outcomes
    it stays ``None`` and the ``audit_row`` carries the detail.
    """

    event_hour: datetime
    trigger: Trigger
    audit_row: AuditRow | None
    exception_message: str | None


@dataclass(frozen=True)
class RunReport:
    """Everything one ``run_once`` call produced.

    - ``started_at`` / ``finished_at``: UTC wall-clock of the run as a
      whole (not any one hour's attempt).
    - ``previous_hour``: the hour the scheduled run was triggered for;
      always the last item in ``hours``.
    - ``hours``: chronologically ordered, oldest retry first, previous
      hour last.
    """

    started_at: datetime
    finished_at: datetime
    previous_hour: datetime
    hours: list[HourOutcome]


def run_once(
    *,
    now: datetime,
    config: RunConfig,
    ingest_fn: IngestFn,
    load_fn: LoadFn,
    audit_client: AuditBQClient,
) -> RunReport:
    """Run one scheduled ingest execution. See module docstring.

    Returns a ``RunReport``; raises only on contract violations in the
    inputs (e.g., ``lookback_hours`` negative). Per-hour failures are
    caught and surfaced through ``HourOutcome``.
    """
    raise NotImplementedError


__all__ = [
    "HourOutcome",
    "IngestFn",
    "LoadFn",
    "RunConfig",
    "RunReport",
    "run_once",
]
