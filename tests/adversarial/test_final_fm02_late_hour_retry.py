"""Final round — FM-02 late-hour retry.

Target: FM-02 (data_contract.md §3.3 + §4.6). The previous hour's first
scheduled attempt 404'd (GH Archive hadn't published the file yet),
leaving a ``raw_ingest_audit`` row with ``outcome='missing'``,
``failure_mode='FM-01'``, ``trigger='schedule'``. On the next scheduled
run the file is published, ``ingest_fn`` returns success, and
``run_once`` must:

- Attempt the previous hour again and route to s2 (one ``load_fn`` call).
- Append an audit row with ``outcome='success'`` and
  ``attempt_number == 2`` — 1 + one prior scheduled failure
  (``compute_attempt_number``, §3.3).

Realistic input: GH Archive published the hour's gzip ~20 minutes after
our scheduled run. The next scheduled run finds the 200 and closes the
gap on the first retry.

Adversarial focus: the "late hour recovered on retry" happy path is the
single biggest reason FM-02 exists in the contract. A regression that
skipped the retry attempt or mislabeled it as attempt 1 would mask the
late-publish behaviour from the audit trail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from osp_ingest.raw_ingest_audit import AuditBQClient, AuditRow
from osp_ingest.run_once import RunConfig, RunReport, run_once
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    IngestResult,
    Outcome,
    Trigger,
)
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result

# Time anchors — mirror tests/ingest/test_run_once.py.
_NOW = datetime(2026, 12, 8, 12, 30, 0, tzinfo=UTC)
_PREV_HOUR = datetime(2026, 12, 8, 11, 0, 0, tzinfo=UTC)
_PREV_HOUR_STR = "2026-12-08-11"
_H08 = datetime(2026, 12, 8, 8, 0, 0, tzinfo=UTC)
_H09 = datetime(2026, 12, 8, 9, 0, 0, tzinfo=UTC)
_H10 = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)

_AUDIT_TABLE = "proj.osp_raw_dev.raw_ingest_audit"
_LABELS = {"component": "ingest", "env": "dev"}


def _audit_row(
    *,
    event_hour: datetime,
    outcome: Outcome = "success",
    trigger: Trigger = "schedule",
    failure_mode: str | None = None,
    attempt_number: int = 1,
    ingest_run_id: str = "prior-run",
) -> AuditRow:
    started = event_hour + timedelta(minutes=5)
    return AuditRow(
        ingest_run_id=ingest_run_id,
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


def _success_result(hour: str, event_hour: datetime) -> IngestResult:
    started = event_hour + timedelta(hours=1, minutes=25)
    return IngestResult(
        hour=hour,
        expected_hour=event_hour,
        ingest_run_id="cur-run",
        trigger="schedule",
        started_at=started,
        finished_at=started + timedelta(seconds=10),
        outcome="success",
        failure_mode=None,
        bytes_downloaded=1_000,
        lines_read=100,
        parquet_rows=100,
        gcs_uri=f"gs://osp-raw-events-dev/gharchive/{hour}.parquet",
        error_message=None,
    )


def _s2_success() -> S2Result:
    return S2Result(
        outcome="success",
        failure_mode=None,
        bq_load_job_id="job_s2",
        rows_loaded=100,
        error_message=None,
    )


@dataclass
class FakeAuditClient:
    priors_by_hour: dict[datetime, list[AuditRow]] = field(default_factory=dict)
    append_calls: list[dict[str, Any]] = field(default_factory=list)

    def fetch_prior_attempts(
        self, *, table_fqn: str, event_hour: datetime
    ) -> list[AuditRow]:
        return list(self.priors_by_hour.get(event_hour, []))

    def append_audit_row(
        self, *, table_fqn: str, row: AuditRow, labels: dict[str, str]
    ) -> None:
        self.append_calls.append(
            {"table_fqn": table_fqn, "row": row, "labels": dict(labels)}
        )


@dataclass
class FakeIngestFn:
    results_by_hour: dict[str, IngestResult] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, *, hour: str, trigger: Trigger) -> IngestResult:
        self.calls.append({"hour": hour, "trigger": trigger})
        if hour in self.results_by_hour:
            return self.results_by_hour[hour]
        y, m, d, h = hour.split("-")
        ev = datetime(int(y), int(m), int(d), int(h), tzinfo=UTC)
        return _success_result(hour, ev)


@dataclass
class FakeLoadFn:
    result: S2Result = field(default_factory=_s2_success)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, *, s1_result: IngestResult) -> S2Result:
        self.calls.append({"s1_result": s1_result})
        return self.result


def _as_audit_client(fake: FakeAuditClient) -> AuditBQClient:
    return fake  # structural Protocol satisfaction


def _call_run_once(
    *, audit: FakeAuditClient, ingest: FakeIngestFn, load: FakeLoadFn
) -> RunReport | None:
    cfg = RunConfig(audit_table_fqn=_AUDIT_TABLE, labels=_LABELS, lookback_hours=3)
    try:
        return run_once(
            now=_NOW,
            config=cfg,
            ingest_fn=ingest,
            load_fn=load,
            audit_client=_as_audit_client(audit),
        )
    except NotImplementedError:
        return None


@pytest.mark.failure_mode("FM-02")
def test_late_hour_succeeds_on_retry_attempt_number_two() -> None:
    # Window lookback hours (08/09/10) all previously successful so the
    # only attempt this run is the previous hour.
    priors: dict[datetime, list[AuditRow]] = {
        _H08: [_audit_row(event_hour=_H08, outcome="success")],
        _H09: [_audit_row(event_hour=_H09, outcome="success")],
        _H10: [_audit_row(event_hour=_H10, outcome="success")],
        # Prev-hour's first scheduled attempt 404'd (FM-01).
        _PREV_HOUR: [
            _audit_row(
                event_hour=_PREV_HOUR,
                outcome="missing",
                trigger="schedule",
                failure_mode="FM-01",
            )
        ],
    }
    audit = FakeAuditClient(priors_by_hour=priors)
    # This run: the file is now published → 200/success.
    ingest = FakeIngestFn(
        results_by_hour={
            _PREV_HOUR_STR: _success_result(_PREV_HOUR_STR, _PREV_HOUR),
        }
    )
    load = FakeLoadFn()

    report = _call_run_once(audit=audit, ingest=ingest, load=load)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    # One load job issued: the retry succeeded through s2.
    assert len(load.calls) == 1, f"expected one s2 load call, got {load.calls!r}"
    # HourOutcome for the previous hour reflects a success audit row with
    # attempt_number == 2 (1 base + 1 prior scheduled failure).
    prev_outcomes = [o for o in report.hours if o.event_hour == _PREV_HOUR]
    assert len(prev_outcomes) == 1
    row = prev_outcomes[0].audit_row
    assert row is not None, "retry success must append an audit row"
    assert row.outcome == "success"
    # 1 + failures_since_success = 1 + 1 = 2
    assert row.attempt_number == 2
