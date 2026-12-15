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

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from osp_ingest.chain import assemble_audit_row
from osp_ingest.hour_loop import hours_to_retry, previous_hour
from osp_ingest.raw_ingest_audit import (
    AuditBQClient,
    AuditRow,
    compute_attempt_number,
    log_outcome,
)
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import IngestResult, Trigger
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result

_log = logging.getLogger(__name__)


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
    if config.lookback_hours < 0:
        raise ValueError(f"lookback_hours must be >= 0, got {config.lookback_hours}")

    started_at = now
    prev_hour = previous_hour(now)

    # Fetch priors per candidate hour. Pattern: one `tabledata.list` call
    # per hour (free, data_contract §4.5). Keeps `AuditBQClient` narrow;
    # the audit table is tiny (~730 rows/month, tables.tf) so N calls is
    # negligible vs a window method. See test_run_once test 11.
    candidate_hours: list[datetime] = []
    cursor = prev_hour - timedelta(hours=config.lookback_hours)
    while cursor < prev_hour:
        candidate_hours.append(cursor)
        cursor += timedelta(hours=1)

    priors_by_hour: dict[datetime, list[AuditRow]] = {}
    for h in [*candidate_hours, prev_hour]:
        priors_by_hour[h] = audit_client.fetch_prior_attempts(
            table_fqn=config.audit_table_fqn, event_hour=h
        )

    all_window_priors = [row for h in candidate_hours for row in priors_by_hour[h]]
    retry_hours = hours_to_retry(
        now=now,
        audit_rows=all_window_priors,
        lookback_hours=config.lookback_hours,
    )

    ordered: list[datetime] = [*retry_hours, prev_hour]
    outcomes: list[HourOutcome] = [
        _attempt_hour(
            event_hour=h,
            priors=priors_by_hour.get(h, []),
            config=config,
            ingest_fn=ingest_fn,
            load_fn=load_fn,
            audit_client=audit_client,
        )
        for h in ordered
    ]

    return RunReport(
        started_at=started_at,
        finished_at=datetime.now(UTC),
        previous_hour=prev_hour,
        hours=outcomes,
    )


def _attempt_hour(
    *,
    event_hour: datetime,
    priors: list[AuditRow],
    config: RunConfig,
    ingest_fn: IngestFn,
    load_fn: LoadFn,
    audit_client: AuditBQClient,
) -> HourOutcome:
    """One hour's attempt. Catches unexpected exceptions and reports them
    as FM-18 (RUNBOOK §3.4); the audit append is attempted either way.
    """
    hour_str = event_hour.strftime("%Y-%m-%d-%H")
    trigger: Trigger = "schedule"

    audit_row: AuditRow | None = None
    exc_msg: str | None = None

    try:
        s1_result = ingest_fn(hour=hour_str, trigger=trigger)
        s2_result: S2Result | None = None
        if s1_result.outcome == "success":
            s2_result = load_fn(s1_result=s1_result)
        audit_row = assemble_audit_row(s1_result, s2_result, prior_attempts=priors)
    except Exception as exc:
        exc_msg = f"pipeline crash: {exc!r}"
        audit_row = _fm18_audit_row(
            event_hour=event_hour,
            trigger=trigger,
            priors=priors,
            error_message=str(exc),
        )

    try:
        audit_client.append_audit_row(
            table_fqn=config.audit_table_fqn,
            row=audit_row,
            labels=config.labels,
        )
    except Exception as exc:
        append_msg = f"append_audit_row raised: {exc!r}"
        exc_msg = f"{exc_msg}; {append_msg}" if exc_msg else append_msg

    log_outcome(audit_row, _log)

    return HourOutcome(
        event_hour=event_hour,
        trigger=trigger,
        audit_row=audit_row,
        exception_message=exc_msg,
    )


def _fm18_audit_row(
    *,
    event_hour: datetime,
    trigger: Trigger,
    priors: list[AuditRow],
    error_message: str,
) -> AuditRow:
    """Synthesize an FM-18 audit row when the pipeline crashed before
    s1 could produce an ``IngestResult`` (RUNBOOK §3.4).
    """
    attempt_at = datetime.now(UTC)
    return AuditRow(
        ingest_run_id=str(uuid.uuid4()),
        event_hour=event_hour,
        trigger=trigger,
        attempt_number=compute_attempt_number(priors, trigger=trigger),
        started_at=attempt_at,
        finished_at=attempt_at,
        outcome="failed",
        failure_mode="FM-18",
        http_status=None,
        bytes_downloaded=None,
        lines_read=None,
        parquet_rows=None,
        rows_loaded=None,
        gcs_uri=None,
        bq_load_job_id=None,
        error_message=error_message,
    )


__all__ = [
    "HourOutcome",
    "IngestFn",
    "LoadFn",
    "RunConfig",
    "RunReport",
    "run_once",
]
