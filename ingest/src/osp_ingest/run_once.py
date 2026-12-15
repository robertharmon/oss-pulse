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

**Per-hour error isolation.** An unexpected exception from s1, s2, or
``assemble_audit_row`` is caught, logged ERROR as FM-18
(data_contract.md §4.6), and recorded in the report *without writing
an audit row for that hour*. §4.6 defines FM-18 as "the attempt leaves
no audit row"; writing one would make §3.3's 3-strike retry cap count
the crash as a scheduled failure and stop auto-retries, contrary to
§4.6's intent that the next scheduled run picks the hour up again. An
exception from ``append_audit_row`` is also caught, surfaced in the
hour's ``exception_message``, and does not stop the loop. Rationale: a
scheduled run is responsible for the *schedule*, not for every hour
landing. A single bad hour should not swallow the other 24 retries.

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
- data_contract.md §4.6 FM-18 (pipeline crash: no audit row)
- RUNBOOK §3.2 (missing-hour log routing)
- ADR 0003 (ingest + build as Cloud Run jobs)
- roadmap.md M3 (orchestrator bullet — hour-loop retry → s1 → s2 →
  audit-append chain)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from osp_ingest.chain import assemble_audit_row
from osp_ingest.hour_loop import hours_to_retry, previous_hour
from osp_ingest.raw_ingest_audit import AuditBQClient, AuditRow, log_outcome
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
      through to ``AuditBQClient.append_audit_row``. (The raw load job
      issued by ``load_fn`` carries s2's own per-attempt label today;
      widening s2's surface to also carry these run-level labels is
      tracked in OPEN_LOOPS.)
    - ``lookback_hours``: size of the retry window
      (data_contract.md §3.3 says 24). Default 24; tests override.
    """

    audit_table_fqn: str
    labels: dict[str, str]
    lookback_hours: int = 24


@dataclass(frozen=True)
class HourOutcome:
    """One hour's result in this run's report.

    - ``audit_row``: the row that was appended on this attempt, or
      ``None`` for an FM-18 pipeline crash (data_contract.md §4.6 —
      "the attempt leaves no audit row"). Still populated when the
      append itself failed; ``exception_message`` then names which
      failure.
    - ``exception_message``: set when the orchestrator caught an
      unexpected exception (FM-18 territory) or when ``append_audit_row``
      raised. ``None`` for normal success / content-failure /
      availability-failure outcomes — the ``audit_row`` carries those.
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
    """One hour's attempt.

    On a caught exception from s1, s2, or ``assemble_audit_row``: no
    audit row is written (data_contract.md §4.6 FM-18 — the attempt
    leaves no audit row), the crash is logged ERROR, and the loop
    continues. On an ``append_audit_row`` failure: the composed row is
    not persisted but the exception is still surfaced in the outcome;
    the next scheduled run will see no audit trace for the hour and
    retry it.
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
        # FM-18: §4.6 says the attempt leaves no audit row. Log ERROR
        # directly here since `log_outcome` needs an AuditRow we don't
        # have, and the retry-counter rule in §3.3 only reads rows that
        # were actually written.
        exc_msg = f"pipeline crash: {exc!r}"
        _log.error(
            "ingest failed: FM-18 pipeline crash (%s)",
            exc_msg,
            extra={
                "hour": event_hour,
                "trigger": trigger,
                "outcome": "failed",
                "failure_mode": "FM-18",
            },
        )

    if audit_row is not None:
        try:
            audit_client.append_audit_row(
                table_fqn=config.audit_table_fqn,
                row=audit_row,
                labels=config.labels,
            )
        except Exception as exc:
            exc_msg = f"append_audit_row raised: {exc!r}"
        log_outcome(audit_row, _log)

    return HourOutcome(
        event_hour=event_hour,
        trigger=trigger,
        audit_row=audit_row,
        exception_message=exc_msg,
    )


__all__ = [
    "HourOutcome",
    "IngestFn",
    "LoadFn",
    "RunConfig",
    "RunReport",
    "run_once",
]
