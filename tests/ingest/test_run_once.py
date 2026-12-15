"""Red tests for the ``run_once`` orchestrator (M3).

Covers the one-execution scheduled-run contract described in
``ingest/src/osp_ingest/run_once.py``:

- ``RunReport`` shape: ``previous_hour == previous_hour(now)`` and
  ``hours`` ends with it (module docstring).
- Hour set = ``previous_hour(now)`` plus every hour ``hours_to_retry``
  flags as owed; chronological order, oldest retry first, previous
  hour last (data_contract.md §3.3, module docstring).
- ``ingest_fn`` is called per hour with the project-format
  ``YYYY-MM-DD-HH`` string and ``trigger='schedule'``.
- s2 (``load_fn``) runs only when s1 succeeded; on ``missing`` /
  ``failed`` s1 outcomes the audit row reflects s1 and ``load_fn`` is
  skipped.
- ``attempt_number`` on the appended audit row matches
  ``compute_attempt_number(priors, trigger='schedule')``.
- WARNING/WARNING/ERROR log routing on 1st/2nd/3rd availability
  failures (RUNBOOK §3.2).
- Per-hour error isolation: an exception from ``ingest_fn`` or
  ``append_audit_row`` is caught, surfaces as ``exception_message``
  on that ``HourOutcome`` (FM-18 per RUNBOOK §3.4), and the loop
  continues.
- ``append_audit_row`` is called with the config's ``audit_table_fqn``
  and ``labels``.
- ``fetch_prior_attempts`` is called with each attempted hour's own
  ``event_hour`` (not the previous hour's for all).

Hand-rolled fakes, no ``unittest.mock``. The stubs commit raises
``NotImplementedError``; every test calls ``run_once`` through a helper
that converts the ``NotImplementedError`` into a ``None`` sentinel so
the first assertion — ``isinstance(report, RunReport)`` — fails as an
assertion, not an import/raise.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from osp_ingest.raw_ingest_audit import AuditBQClient, AuditRow
from osp_ingest.run_once import (
    RunConfig,
    RunReport,
    run_once,
)
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    IngestResult,
    Outcome,
    Trigger,
)
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result

# -----------------------------------------------------------------------------
# Time anchors.
#
# _NOW = 2026-12-08 12:30 UTC. previous_hour(now) = 2026-12-08 11:00 UTC.
# With lookback_hours=3 the retry window is [08:00, 11:00), i.e. the three
# hours 08:00, 09:00, 10:00.
# -----------------------------------------------------------------------------

_NOW = datetime(2026, 12, 8, 12, 30, 0, tzinfo=UTC)
_PREV_HOUR = datetime(2026, 12, 8, 11, 0, 0, tzinfo=UTC)
_PREV_HOUR_STR = "2026-12-08-11"
_H08 = datetime(2026, 12, 8, 8, 0, 0, tzinfo=UTC)
_H09 = datetime(2026, 12, 8, 9, 0, 0, tzinfo=UTC)
_H10 = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)
_H08_STR = "2026-12-08-08"
_H09_STR = "2026-12-08-09"
_H10_STR = "2026-12-08-10"

_AUDIT_TABLE = "proj.osp_raw_dev.raw_ingest_audit"
_LABELS = {"component": "ingest", "env": "dev"}


# -----------------------------------------------------------------------------
# Hand-rolled fakes.
# -----------------------------------------------------------------------------


def _audit_row(
    *,
    event_hour: datetime,
    outcome: Outcome = "success",
    trigger: Trigger = "schedule",
    started_at: datetime | None = None,
    failure_mode: str | None = None,
    attempt_number: int = 1,
    ingest_run_id: str = "prior-run",
) -> AuditRow:
    if started_at is None:
        started_at = event_hour + timedelta(minutes=5)
    return AuditRow(
        ingest_run_id=ingest_run_id,
        event_hour=event_hour,
        trigger=trigger,
        attempt_number=attempt_number,
        started_at=started_at,
        finished_at=started_at + timedelta(seconds=1),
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


def _ingest_result(
    *,
    hour: str,
    event_hour: datetime,
    outcome: Outcome = "success",
    failure_mode: str | None = None,
    trigger: Trigger = "schedule",
    error_message: str | None = None,
    ingest_run_id: str = "cur-run",
) -> IngestResult:
    started = event_hour + timedelta(hours=1, minutes=5)
    return IngestResult(
        hour=hour,
        expected_hour=event_hour,
        ingest_run_id=ingest_run_id,
        trigger=trigger,
        started_at=started,
        finished_at=started + timedelta(seconds=10),
        outcome=outcome,
        failure_mode=failure_mode,
        bytes_downloaded=1_000 if outcome != "missing" else None,
        lines_read=100 if outcome == "success" else None,
        parquet_rows=100 if outcome == "success" else None,
        gcs_uri=(
            f"gs://osp-raw-events-dev/gharchive/{hour}.parquet"
            if outcome == "success"
            else None
        ),
        error_message=error_message,
    )


def _s2_success(rows_loaded: int = 100) -> S2Result:
    return S2Result(
        outcome="success",
        failure_mode=None,
        bq_load_job_id="job_s2",
        rows_loaded=rows_loaded,
        error_message=None,
    )


@dataclass
class FakeAuditClient:
    """Stand-in for ``AuditBQClient``.

    ``priors_by_hour`` is consulted on each ``fetch_prior_attempts``
    call keyed by the requested ``event_hour``. Hours not present in
    the map get ``[]`` — which, for a lookback hour, makes
    ``hours_to_retry`` flag it as owed (no success, no content
    failure, 0 failed scheduled attempts < 3).
    """

    priors_by_hour: dict[datetime, list[AuditRow]] = field(default_factory=dict)
    append_raises: bool = False
    fetch_calls: list[datetime] = field(default_factory=list)
    append_calls: list[dict[str, Any]] = field(default_factory=list)

    def fetch_prior_attempts(
        self, *, table_fqn: str, event_hour: datetime
    ) -> list[AuditRow]:
        self.fetch_calls.append(event_hour)
        return list(self.priors_by_hour.get(event_hour, []))

    def append_audit_row(
        self, *, table_fqn: str, row: AuditRow, labels: dict[str, str]
    ) -> None:
        self.append_calls.append(
            {"table_fqn": table_fqn, "row": row, "labels": dict(labels)}
        )
        if self.append_raises:
            raise RuntimeError("bq load job failed")


@dataclass
class FakeIngestFn:
    results_by_hour: dict[str, IngestResult] = field(default_factory=dict)
    exception_by_hour: dict[str, Exception] = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, *, hour: str, trigger: Trigger) -> IngestResult:
        self.calls.append({"hour": hour, "trigger": trigger})
        if hour in self.exception_by_hour:
            raise self.exception_by_hour[hour]
        if hour in self.results_by_hour:
            return self.results_by_hour[hour]
        # Default: success for that hour at the matching event_hour.
        event_hour = _event_hour_for_project_hour(hour)
        return _ingest_result(hour=hour, event_hour=event_hour, outcome="success")


@dataclass
class FakeLoadFn:
    result: S2Result = field(default_factory=_s2_success)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, *, s1_result: IngestResult) -> S2Result:
        self.calls.append({"s1_result": s1_result})
        return self.result


def _event_hour_for_project_hour(hour: str) -> datetime:
    # "2026-12-08-11" -> datetime(2026, 12, 8, 11, tzinfo=UTC)
    y, m, d, h = hour.split("-")
    return datetime(int(y), int(m), int(d), int(h), tzinfo=UTC)


# -----------------------------------------------------------------------------
# Helpers.
# -----------------------------------------------------------------------------


def _seed_all_success(priors: dict[datetime, list[AuditRow]]) -> None:
    """Pre-populate the window hours as already-successful so
    ``hours_to_retry`` returns [] (isolates the previous-hour path).
    """
    for h in (_H08, _H09, _H10):
        priors.setdefault(h, [_audit_row(event_hour=h, outcome="success")])


def _call_run_once(
    *,
    now: datetime = _NOW,
    config: RunConfig | None = None,
    ingest_fn: FakeIngestFn | None = None,
    load_fn: FakeLoadFn | None = None,
    audit_client: FakeAuditClient | None = None,
) -> RunReport | None:
    """Invoke ``run_once`` and return the report; convert the stub's
    ``NotImplementedError`` into ``None`` so the *first* assertion in
    each test — ``isinstance(report, RunReport)`` — is what fails.
    """
    cfg = config or RunConfig(
        audit_table_fqn=_AUDIT_TABLE, labels=_LABELS, lookback_hours=3
    )
    ing = ingest_fn or FakeIngestFn()
    ldr = load_fn or FakeLoadFn()
    aud = audit_client or FakeAuditClient()
    try:
        return run_once(
            now=now,
            config=cfg,
            ingest_fn=ing,
            load_fn=ldr,
            audit_client=_as_audit_client(aud),
        )
    except NotImplementedError:
        return None


def _as_audit_client(fake: FakeAuditClient) -> AuditBQClient:
    # FakeAuditClient satisfies the AuditBQClient Protocol structurally.
    return fake


# -----------------------------------------------------------------------------
# Tests.
# -----------------------------------------------------------------------------


def test_report_previous_hour_equals_now_prev_hour_and_hours_ends_with_it() -> None:
    # No retries owed (all lookback hours marked success) → only the
    # previous hour is attempted. report.previous_hour == _PREV_HOUR;
    # report.hours[-1].event_hour == _PREV_HOUR.
    priors: dict[datetime, list[AuditRow]] = {}
    _seed_all_success(priors)
    priors[_PREV_HOUR] = []  # no prior for the previous hour
    audit = FakeAuditClient(priors_by_hour=priors)

    report = _call_run_once(audit_client=audit)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    assert report.previous_hour == _PREV_HOUR
    assert len(report.hours) >= 1
    assert report.hours[-1].event_hour == _PREV_HOUR


def test_window_fully_successful_yields_one_hour_outcome() -> None:
    # Every lookback hour has a success row ⇒ hours_to_retry = [].
    # Only the previous hour is attempted.
    priors: dict[datetime, list[AuditRow]] = {}
    _seed_all_success(priors)
    priors[_PREV_HOUR] = []
    audit = FakeAuditClient(priors_by_hour=priors)

    report = _call_run_once(audit_client=audit)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    assert len(report.hours) == 1
    assert report.hours[0].event_hour == _PREV_HOUR


def test_two_retries_owed_precede_previous_hour_in_chronological_order() -> None:
    # 08:00 and 09:00 owed (empty priors), 10:00 successful, prev_hour empty.
    # Expected order: [08:00, 09:00, 11:00].
    priors: dict[datetime, list[AuditRow]] = {
        _H08: [],
        _H09: [],
        _H10: [_audit_row(event_hour=_H10, outcome="success")],
        _PREV_HOUR: [],
    }
    audit = FakeAuditClient(priors_by_hour=priors)

    report = _call_run_once(audit_client=audit)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    assert len(report.hours) == 3
    got_hours = [o.event_hour for o in report.hours]
    assert got_hours == [_H08, _H09, _PREV_HOUR]


def test_ingest_fn_called_with_project_format_hour_and_schedule_trigger() -> None:
    priors: dict[datetime, list[AuditRow]] = {}
    _seed_all_success(priors)
    priors[_PREV_HOUR] = []
    audit = FakeAuditClient(priors_by_hour=priors)
    ingest = FakeIngestFn()

    report = _call_run_once(audit_client=audit, ingest_fn=ingest)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    # Previous hour must have been called with "2026-12-08-11" (zero-padded).
    prev_calls = [c for c in ingest.calls if c["hour"] == _PREV_HOUR_STR]
    assert len(prev_calls) == 1, (
        f"expected one call for previous hour, got {ingest.calls!r}"
    )
    assert prev_calls[0]["trigger"] == "schedule"


def test_s2_skipped_when_s1_missing_and_audit_row_reflects_s1_outcome() -> None:
    priors: dict[datetime, list[AuditRow]] = {}
    _seed_all_success(priors)
    priors[_PREV_HOUR] = []
    audit = FakeAuditClient(priors_by_hour=priors)
    ingest = FakeIngestFn(
        results_by_hour={
            _PREV_HOUR_STR: _ingest_result(
                hour=_PREV_HOUR_STR,
                event_hour=_PREV_HOUR,
                outcome="missing",
                failure_mode="FM-01",
                error_message="HTTP 404",
            )
        }
    )
    load = FakeLoadFn()

    report = _call_run_once(audit_client=audit, ingest_fn=ingest, load_fn=load)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    # load_fn must not have been called since s1 did not succeed.
    assert load.calls == []
    # Appended audit row reflects the s1 missing outcome.
    assert len(audit.append_calls) == 1
    appended = audit.append_calls[0]["row"]
    assert appended.outcome == "missing"
    assert appended.failure_mode == "FM-01"


def test_attempt_number_matches_compute_attempt_number_for_prev_hour_priors() -> None:
    # One prior failed scheduled FM-01 attempt for prev_hour → attempt 2.
    # (compute_attempt_number: 1 + failures_since_success = 1 + 1 = 2.)
    prior_fail = _audit_row(
        event_hour=_PREV_HOUR,
        outcome="failed",
        trigger="schedule",
        failure_mode="FM-01",
        started_at=_PREV_HOUR + timedelta(minutes=5),
    )
    priors: dict[datetime, list[AuditRow]] = {_PREV_HOUR: [prior_fail]}
    _seed_all_success(priors)
    audit = FakeAuditClient(priors_by_hour=priors)

    report = _call_run_once(audit_client=audit)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    # Exactly one append (the previous hour) with attempt_number == 2.
    prev_appends = [c for c in audit.append_calls if c["row"].event_hour == _PREV_HOUR]
    assert len(prev_appends) == 1
    assert prev_appends[0]["row"].attempt_number == 2


@pytest.mark.parametrize(
    ("prior_failures", "expected_level"),
    [
        (0, logging.WARNING),  # attempt 1 → WARNING (RUNBOOK §3.2)
        (1, logging.WARNING),  # attempt 2 → WARNING
        (2, logging.ERROR),  # attempt 3 → ERROR
    ],
)
def test_missing_hour_log_level_follows_attempt_number(
    prior_failures: int,
    expected_level: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Build prior_failures FM-01 scheduled failures for prev_hour.
    priors_prev = [
        _audit_row(
            event_hour=_PREV_HOUR,
            outcome="failed",
            trigger="schedule",
            failure_mode="FM-01",
            started_at=_PREV_HOUR + timedelta(minutes=5 + i),
        )
        for i in range(prior_failures)
    ]
    priors: dict[datetime, list[AuditRow]] = {_PREV_HOUR: priors_prev}
    _seed_all_success(priors)
    audit = FakeAuditClient(priors_by_hour=priors)
    ingest = FakeIngestFn(
        results_by_hour={
            _PREV_HOUR_STR: _ingest_result(
                hour=_PREV_HOUR_STR,
                event_hour=_PREV_HOUR,
                outcome="missing",
                failure_mode="FM-01",
                error_message="HTTP 404",
            )
        }
    )

    with caplog.at_level(logging.DEBUG):
        report = _call_run_once(audit_client=audit, ingest_fn=ingest)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    # Find the log record emitted for the previous hour's attempt.
    matching = [
        r
        for r in caplog.records
        if getattr(r, "outcome", None) == "missing"
        and getattr(r, "failure_mode", None) == "FM-01"
    ]
    assert len(matching) >= 1, (
        f"no missing/FM-01 log records found in {caplog.records!r}"
    )
    assert matching[-1].levelno == expected_level


def test_ingest_exception_isolated_as_fm18_and_loop_continues() -> None:
    # Two retries owed (_H08 and _H09) + previous hour.
    # ingest_fn raises on _H08; _H09 and _PREV_HOUR succeed.
    #
    # Per data_contract.md §4.6 (FM-18, "Ingest killed mid-attempt"):
    # the attempt leaves **no audit row**. So for the crashed hour:
    # - no audit row is written (retry counter does not advance; the
    #   next scheduled run will retry the hour under the §3.3 rule);
    # - the HourOutcome surfaces the exception via ``exception_message``
    #   and carries ``audit_row is None``.
    # The loop still continues: _H09 and _PREV_HOUR produce normal
    # success outcomes.
    priors: dict[datetime, list[AuditRow]] = {
        _H08: [],
        _H09: [],
        _H10: [_audit_row(event_hour=_H10, outcome="success")],
        _PREV_HOUR: [],
    }
    audit = FakeAuditClient(priors_by_hour=priors)
    ingest = FakeIngestFn(
        exception_by_hour={_H08_STR: RuntimeError("boom in s1")},
    )

    report = _call_run_once(audit_client=audit, ingest_fn=ingest)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    assert len(report.hours) == 3, (
        f"loop should continue past the exception; got {report.hours!r}"
    )
    bad = report.hours[0]
    assert bad.event_hour == _H08
    assert bad.exception_message is not None
    assert "boom in s1" in bad.exception_message
    # §4.6: the attempt leaves no audit row.
    assert bad.audit_row is None, (
        f"FM-18 contract: no audit row for crashed hour; got {bad.audit_row!r}"
    )
    # And nothing was appended for _H08 — retry counter does not advance.
    h08_appends = [c for c in audit.append_calls if c["row"].event_hour == _H08]
    assert h08_appends == [], (
        f"FM-18 contract: no append for crashed hour; got {h08_appends!r}"
    )
    # Subsequent hours produced normal outcomes with no exception, and
    # were appended as normal successes.
    assert report.hours[1].exception_message is None
    assert report.hours[1].event_hour == _H09
    assert report.hours[2].exception_message is None
    assert report.hours[2].event_hour == _PREV_HOUR
    appended_hours = [c["row"].event_hour for c in audit.append_calls]
    assert _H09 in appended_hours
    assert _PREV_HOUR in appended_hours
    for c in audit.append_calls:
        if c["row"].event_hour in (_H09, _PREV_HOUR):
            assert c["row"].outcome == "success"


def test_append_audit_row_exception_surfaces_and_loop_continues() -> None:
    # Two retries owed + previous hour. append_audit_row raises for every
    # append. Each HourOutcome has exception_message set, and the loop
    # still produces three outcomes.
    priors: dict[datetime, list[AuditRow]] = {
        _H08: [],
        _H09: [],
        _H10: [_audit_row(event_hour=_H10, outcome="success")],
        _PREV_HOUR: [],
    }
    audit = FakeAuditClient(priors_by_hour=priors, append_raises=True)

    report = _call_run_once(audit_client=audit)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    assert len(report.hours) == 3
    for outcome in report.hours:
        assert outcome.exception_message is not None, (
            f"expected exception surfaced for {outcome.event_hour}"
        )


def test_append_audit_row_called_with_config_table_fqn_and_labels() -> None:
    priors: dict[datetime, list[AuditRow]] = {}
    _seed_all_success(priors)
    priors[_PREV_HOUR] = []
    audit = FakeAuditClient(priors_by_hour=priors)
    config = RunConfig(
        audit_table_fqn="custom-proj.custom_ds.raw_ingest_audit",
        labels={"component": "ingest", "env": "dev", "run": "scheduled"},
        lookback_hours=3,
    )

    report = _call_run_once(audit_client=audit, config=config)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    assert len(audit.append_calls) >= 1
    first = audit.append_calls[0]
    assert first["table_fqn"] == "custom-proj.custom_ds.raw_ingest_audit"
    assert first["labels"] == {
        "component": "ingest",
        "env": "dev",
        "run": "scheduled",
    }


def test_fetch_prior_attempts_called_with_each_attempted_hour() -> None:
    # Two retries owed (_H08, _H09) + prev_hour (_PREV_HOUR). All three
    # must appear among fetch_prior_attempts' event_hour arguments —
    # not just the previous hour three times.
    priors: dict[datetime, list[AuditRow]] = {
        _H08: [],
        _H09: [],
        _H10: [_audit_row(event_hour=_H10, outcome="success")],
        _PREV_HOUR: [],
    }
    audit = FakeAuditClient(priors_by_hour=priors)

    report = _call_run_once(audit_client=audit)

    assert isinstance(report, RunReport), (
        "run_once stub should return a RunReport; got None (NotImplementedError)"
    )
    fetched = set(audit.fetch_calls)
    seen = audit.fetch_calls
    assert _H08 in fetched, f"expected fetch for {_H08}, saw {seen!r}"
    assert _H09 in fetched, f"expected fetch for {_H09}, saw {seen!r}"
    assert _PREV_HOUR in fetched, f"expected fetch for {_PREV_HOUR}, saw {seen!r}"
