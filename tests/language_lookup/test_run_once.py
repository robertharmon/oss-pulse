"""Red tests for ``osp_language.run_once.run_language_once``.

Covers the weekly one-execution contract described in
``language_lookup/src/osp_language/run_once.py``:

- ``RunReport`` shape (``outcome``, ``repos_attempted``, ``repos_cached``,
  ``repos_skipped``, ``merged_row_count``, ``started_at``, ``finished_at``).
- BQ call sequence: ``fetch_repo_set_since`` → ``fetch_existing_cache`` →
  ``load_cache_rows`` → ``swap_staging_to_cache`` → ``drop_table`` once each.
- ``cutoff`` passed to ``fetch_repo_set_since`` == ``now - timedelta(
  days=config.cutoff_days)`` (ADR 0006 §3 "Repo set source").
- Priority order follows ``cache.prioritize`` (ADR 0006 §3).
- 200 writes a row (``primary_language`` from body, ``http_status=200``,
  ``not_found=False``).
- 404 writes a row with NULL language and ``not_found=True``, ``http_status=404``
  (ADR 0006 §5 "Per-repo 404").
- 403 / 429 / 5xx skip (do not write a new row; counted in ``repos_skipped``)
  per ADR 0006 §5 "per-repo errors ... keep the previous cache row".
- Merge: untouched existing rows carry forward; new rows overwrite by
  ``repo_id`` (module docstring step 5).
- ``labels`` thread through on every BQ call (cost_model §10).
- Empty candidate set → outcome ``no_candidates``, no staging / swap / drop.
- ``fetched_at`` stamped from ``now``.

Hand-rolled fakes, no ``unittest.mock``. The stubs commit raises
``NotImplementedError``; every test calls ``run_language_once`` through a
helper that converts the ``NotImplementedError`` into a ``None`` sentinel so
the first assertion — ``isinstance(report, RunReport)`` — fails as an
``AssertionError``, not an import/raise.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from osp_language.bq_io import LanguageCacheBQClient
from osp_language.cache import CacheRow
from osp_language.run_once import (
    GitHubFetcher,
    RunConfig,
    RunReport,
    run_language_once,
)

# -----------------------------------------------------------------------------
# Time anchors + fixed inputs.
# -----------------------------------------------------------------------------

_NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)

_SOURCE_FQN = "proj.osp_marts_dev.fct_events"
_CACHE_FQN = "proj.osp_analytics_dev.repo_primary_language"
_STAGING_FQN = "proj.osp_analytics_dev.repo_primary_language__staging"
_LABELS = {"component": "language", "env": "dev"}


def _default_config(cutoff_days: int = 90) -> RunConfig:
    return RunConfig(
        source_fqn=_SOURCE_FQN,
        cache_fqn=_CACHE_FQN,
        staging_fqn=_STAGING_FQN,
        labels=dict(_LABELS),
        cutoff_days=cutoff_days,
    )


def _ratelimit_headers(remaining: int = 5000) -> dict[str, str]:
    # Reset one hour in the future (seconds since epoch).
    reset = int((_NOW + timedelta(hours=1)).timestamp())
    return {
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(reset),
    }


def _body_200(language: str | None) -> bytes:
    # Mimic the minimum GitHub response shape parse_response expects.
    return json.dumps({"language": language, "id": 1, "name": "r"}).encode("utf-8")


# -----------------------------------------------------------------------------
# Hand-rolled fakes (no Mock / MagicMock).
# -----------------------------------------------------------------------------


@dataclass
class FakeBQClient:
    """Structural ``LanguageCacheBQClient``.

    Seed inputs via ``candidate_set`` (what ``fetch_repo_set_since`` returns)
    and ``existing_cache`` (what ``fetch_existing_cache`` returns). Every
    call is recorded in ``call_log`` so tests can assert order. The rows
    passed to ``load_cache_rows`` get stashed in ``loaded_rows`` so tests
    can assert on the staging payload.
    """

    candidate_set: set[int] = field(default_factory=set)
    existing_cache: list[CacheRow] = field(default_factory=list)
    call_log: list[str] = field(default_factory=list)
    labels_by_call: dict[str, dict[str, str]] = field(default_factory=dict)
    cutoff_seen: datetime | None = None
    source_fqn_seen: str | None = None
    cache_fqn_seen: str | None = None
    staging_fqn_seen: str | None = None
    swap_target_seen: str | None = None
    swap_staging_seen: str | None = None
    drop_table_seen: str | None = None
    loaded_rows: list[CacheRow] = field(default_factory=list)
    load_calls: int = 0

    def fetch_repo_set_since(
        self, *, source_fqn: str, cutoff: datetime, labels: dict[str, str]
    ) -> set[int]:
        self.call_log.append("fetch_repo_set_since")
        self.labels_by_call["fetch_repo_set_since"] = dict(labels)
        self.cutoff_seen = cutoff
        self.source_fqn_seen = source_fqn
        return set(self.candidate_set)

    def fetch_existing_cache(
        self, *, cache_fqn: str, labels: dict[str, str]
    ) -> list[CacheRow]:
        self.call_log.append("fetch_existing_cache")
        self.labels_by_call["fetch_existing_cache"] = dict(labels)
        self.cache_fqn_seen = cache_fqn
        return list(self.existing_cache)

    def load_cache_rows(
        self,
        *,
        staging_fqn: str,
        rows: list[CacheRow],
        labels: dict[str, str],
    ) -> None:
        self.call_log.append("load_cache_rows")
        self.labels_by_call["load_cache_rows"] = dict(labels)
        self.staging_fqn_seen = staging_fqn
        self.loaded_rows = list(rows)
        self.load_calls += 1

    def swap_staging_to_cache(
        self,
        *,
        target_fqn: str,
        staging_fqn: str,
        labels: dict[str, str],
    ) -> None:
        self.call_log.append("swap_staging_to_cache")
        self.labels_by_call["swap_staging_to_cache"] = dict(labels)
        self.swap_target_seen = target_fqn
        self.swap_staging_seen = staging_fqn

    def drop_table(self, *, table_fqn: str, labels: dict[str, str]) -> None:
        self.call_log.append("drop_table")
        self.labels_by_call["drop_table"] = dict(labels)
        self.drop_table_seen = table_fqn


@dataclass
class FakeGitHubFetcher:
    """Pre-canned ``(status, headers, body)`` triples by ``repo_id``.

    Records call order in ``calls`` so tests can assert the orchestrator
    walked the prioritized list in order.
    """

    responses_by_repo_id: dict[int, tuple[int, dict[str, str], bytes]] = field(
        default_factory=dict
    )
    calls: list[int] = field(default_factory=list)

    def fetch_repo(self, repo_id: int) -> tuple[int, dict[str, str], bytes]:
        self.calls.append(repo_id)
        return self.responses_by_repo_id[repo_id]


def _cache_row(
    *,
    repo_id: int,
    primary_language: str | None = "Python",
    fetched_at: datetime | None = None,
    http_status: int = 200,
    not_found: bool = False,
) -> CacheRow:
    if fetched_at is None:
        fetched_at = _NOW - timedelta(days=30)
    return CacheRow(
        repo_id=repo_id,
        primary_language=primary_language,
        fetched_at=fetched_at,
        http_status=http_status,
        not_found=not_found,
    )


# -----------------------------------------------------------------------------
# Helpers.
# -----------------------------------------------------------------------------


def _call_run_once(
    *,
    now: datetime = _NOW,
    config: RunConfig | None = None,
    bq_client: FakeBQClient | None = None,
    github_fetcher: FakeGitHubFetcher | None = None,
) -> RunReport | None:
    """Invoke ``run_language_once`` and return the report; convert the
    stub's ``NotImplementedError`` into ``None`` so the first assertion in
    each test — ``isinstance(report, RunReport)`` — is what fails.
    """
    cfg = config or _default_config()
    bq = bq_client or FakeBQClient()
    gh = github_fetcher or FakeGitHubFetcher()
    try:
        return run_language_once(
            now=now,
            config=cfg,
            bq_client=cast(LanguageCacheBQClient, bq),
            github_fetcher=cast(GitHubFetcher, gh),
        )
    except NotImplementedError:
        return None


# -----------------------------------------------------------------------------
# Tests.
# -----------------------------------------------------------------------------


def test_report_shape_fields_populated() -> None:
    # One candidate, 200 response → success outcome with populated fields.
    bq = FakeBQClient(candidate_set={100}, existing_cache=[])
    gh = FakeGitHubFetcher(
        responses_by_repo_id={100: (200, _ratelimit_headers(), _body_200("Python"))}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
        " (NotImplementedError)"
    )
    assert report.outcome == "success"
    assert report.repos_attempted == 1
    assert report.repos_cached == 1
    assert report.repos_skipped == 0
    assert report.merged_row_count == 1
    assert isinstance(report.started_at, datetime)
    assert isinstance(report.finished_at, datetime)
    assert report.finished_at >= report.started_at


def test_bq_call_sequence_each_once_in_order() -> None:
    # One candidate with a cacheable (200) response → the full five-call
    # sequence runs, each exactly once, in the documented order.
    bq = FakeBQClient(candidate_set={100})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={100: (200, _ratelimit_headers(), _body_200("Go"))}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert bq.call_log == [
        "fetch_repo_set_since",
        "fetch_existing_cache",
        "load_cache_rows",
        "swap_staging_to_cache",
        "drop_table",
    ]


@pytest.mark.parametrize("cutoff_days", [90, 7])
def test_cutoff_equals_now_minus_cutoff_days(cutoff_days: int) -> None:
    # cutoff passed to fetch_repo_set_since must equal now - timedelta(
    # days=cutoff_days). ADR 0006 §3 "Repo set source".
    #
    # Hand arithmetic (cutoff_days=90):
    #   _NOW                 = 2026-12-15 12:00 UTC
    #   90 days              = timedelta(days=90)
    #   _NOW - 90 days       = 2026-09-16 12:00 UTC
    # Hand arithmetic (cutoff_days=7):
    #   _NOW - 7 days        = 2026-12-08 12:00 UTC
    bq = FakeBQClient(candidate_set=set())
    cfg = _default_config(cutoff_days=cutoff_days)

    report = _call_run_once(config=cfg, bq_client=bq)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert bq.cutoff_seen == _NOW - timedelta(days=cutoff_days)


def test_priority_order_new_then_stale_then_routine() -> None:
    # Three candidates in distinct priority buckets per cache.prioritize:
    #   new_id=100     → not in cache
    #   stale_id=200   → cache fetched_at = _NOW - 20 days (>=14 → stale)
    #   routine_id=300 → cache fetched_at = _NOW - 10 days (>=7 but <14)
    # Expected fetch order: [100, 200, 300].
    new_id, stale_id, routine_id = 100, 200, 300
    bq = FakeBQClient(
        candidate_set={new_id, stale_id, routine_id},
        existing_cache=[
            _cache_row(repo_id=stale_id, fetched_at=_NOW - timedelta(days=20)),
            _cache_row(repo_id=routine_id, fetched_at=_NOW - timedelta(days=10)),
        ],
    )
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            new_id: (200, _ratelimit_headers(), _body_200("Python")),
            stale_id: (200, _ratelimit_headers(), _body_200("Go")),
            routine_id: (200, _ratelimit_headers(), _body_200("Rust")),
        }
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert gh.calls == [new_id, stale_id, routine_id]


def test_200_response_writes_cache_row() -> None:
    bq = FakeBQClient(candidate_set={100})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={100: (200, _ratelimit_headers(), _body_200("Python"))}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    row = next((r for r in bq.loaded_rows if r.repo_id == 100), None)
    assert row is not None, f"expected row for repo 100 in {bq.loaded_rows!r}"
    assert row.primary_language == "Python"
    assert row.http_status == 200
    assert row.not_found is False
    assert row.fetched_at == _NOW


def test_404_response_writes_row_with_null_language_and_not_found_true() -> None:
    bq = FakeBQClient(candidate_set={101})
    gh = FakeGitHubFetcher(responses_by_repo_id={101: (404, _ratelimit_headers(), b"")})

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    row = next((r for r in bq.loaded_rows if r.repo_id == 101), None)
    assert row is not None, f"expected row for repo 101 in {bq.loaded_rows!r}"
    assert row.primary_language is None
    assert row.not_found is True
    assert row.http_status == 404
    assert row.fetched_at == _NOW


def test_403_skips_and_preserves_existing_cache_row() -> None:
    # Existing cache has repo 500 with language "Java"; current run gets
    # 403 for 500. Existing row carries forward unchanged; no new row
    # for 500 in staging; report counts it as skipped.
    old_fetched = _NOW - timedelta(days=10)
    bq = FakeBQClient(
        candidate_set={500},
        existing_cache=[
            _cache_row(
                repo_id=500,
                primary_language="Java",
                fetched_at=old_fetched,
                http_status=200,
            ),
        ],
    )
    gh = FakeGitHubFetcher(
        responses_by_repo_id={500: (403, _ratelimit_headers(remaining=0), b"")}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.repos_skipped == 1
    assert report.repos_cached == 0
    rows_for_500 = [r for r in bq.loaded_rows if r.repo_id == 500]
    assert len(rows_for_500) == 1, (
        f"expected exactly one carried-forward row for 500; got {rows_for_500!r}"
    )
    preserved = rows_for_500[0]
    assert preserved.primary_language == "Java"
    assert preserved.fetched_at == old_fetched
    assert preserved.http_status == 200


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_other_error_statuses_skip(status: int) -> None:
    # 429 / 5xx all skip: not counted in repos_cached, and no NEW row
    # for that repo in the staging load (any row present must be a
    # carry-forward of an existing cache row, not a freshly-built one).
    bq = FakeBQClient(candidate_set={700}, existing_cache=[])
    gh = FakeGitHubFetcher(
        responses_by_repo_id={700: (status, _ratelimit_headers(), b"")}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.repos_skipped == 1
    assert report.repos_cached == 0
    # No existing cache ⇒ no carry-forward. Staging should contain no
    # row for 700. A fresh row would have fetched_at == _NOW.
    rows_for_700 = [r for r in bq.loaded_rows if r.repo_id == 700]
    assert rows_for_700 == [], (
        f"status {status} should skip; staging should not hold a fresh row;"
        f" got {rows_for_700!r}"
    )


def test_merge_untouched_existing_row_carries_forward() -> None:
    # Existing cache has repo 42 (not in current candidate set); it must
    # appear verbatim in the staging load. Module docstring step 5.
    preserved = _cache_row(
        repo_id=42,
        primary_language="Ruby",
        fetched_at=_NOW - timedelta(days=5),
        http_status=200,
    )
    bq = FakeBQClient(
        candidate_set={100},  # 42 NOT in candidates
        existing_cache=[preserved],
    )
    gh = FakeGitHubFetcher(
        responses_by_repo_id={100: (200, _ratelimit_headers(), _body_200("Python"))}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    row_42 = next((r for r in bq.loaded_rows if r.repo_id == 42), None)
    assert row_42 is not None, (
        f"merge should preserve untouched row 42; staging had {bq.loaded_rows!r}"
    )
    assert row_42 == preserved


def test_merge_new_row_overwrites_existing_by_repo_id() -> None:
    # Existing cache has repo 42 with language "Ruby"; current fetch
    # returns 200 with language "Python" for 42. Staging must hold the
    # NEW language, not the old one.
    bq = FakeBQClient(
        candidate_set={42},
        existing_cache=[
            _cache_row(
                repo_id=42,
                primary_language="Ruby",
                fetched_at=_NOW - timedelta(days=20),
                http_status=200,
            ),
        ],
    )
    gh = FakeGitHubFetcher(
        responses_by_repo_id={42: (200, _ratelimit_headers(), _body_200("Python"))}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    rows_for_42 = [r for r in bq.loaded_rows if r.repo_id == 42]
    assert len(rows_for_42) == 1, (
        f"merge should overwrite by repo_id, not duplicate; got {rows_for_42!r}"
    )
    assert rows_for_42[0].primary_language == "Python"
    assert rows_for_42[0].fetched_at == _NOW


def test_labels_thread_through_on_every_bq_call() -> None:
    # cost_model §10: labels on every BQ call.
    bq = FakeBQClient(candidate_set={100})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={100: (200, _ratelimit_headers(), _body_200("Python"))}
    )
    cfg = _default_config()

    report = _call_run_once(config=cfg, bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    for method in (
        "fetch_repo_set_since",
        "fetch_existing_cache",
        "load_cache_rows",
        "swap_staging_to_cache",
        "drop_table",
    ):
        assert bq.labels_by_call.get(method) == cfg.labels, (
            f"{method} should receive config.labels={cfg.labels!r};"
            f" got {bq.labels_by_call.get(method)!r}"
        )


def test_empty_candidate_set_skips_staging_and_reports_no_candidates() -> None:
    # fetch_repo_set_since returns empty → skip load_cache_rows,
    # swap_staging_to_cache, drop_table. Module docstring: "nothing to
    # write and nothing to supersede."
    bq = FakeBQClient(candidate_set=set(), existing_cache=[])

    report = _call_run_once(bq_client=bq)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.outcome == "no_candidates"
    assert report.repos_attempted == 0
    assert report.merged_row_count == 0
    assert "load_cache_rows" not in bq.call_log
    assert "swap_staging_to_cache" not in bq.call_log
    assert "drop_table" not in bq.call_log


def test_report_counts_mixed_outcomes() -> None:
    # 3 attempted: 2 cached (200 + 404), 1 skipped (429).
    # Existing cache has 1 row for a repo NOT in candidates (999), so
    # merged = {999 carried, 100 new, 101 new} = 3.
    # Hand arithmetic:
    #   repos_attempted  = 3
    #   repos_cached     = 2  (100 via 200; 101 via 404)
    #   repos_skipped    = 1  (102 via 429)
    #   merged_row_count = 1 (carried) + 2 (cached) = 3
    preserved = _cache_row(
        repo_id=999,
        primary_language="Rust",
        fetched_at=_NOW - timedelta(days=3),
    )
    bq = FakeBQClient(
        candidate_set={100, 101, 102},
        existing_cache=[preserved],
    )
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (200, _ratelimit_headers(), _body_200("Python")),
            101: (404, _ratelimit_headers(), b""),
            102: (429, _ratelimit_headers(remaining=0), b""),
        }
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.repos_attempted == 3
    assert report.repos_cached == 2
    assert report.repos_skipped == 1
    assert report.merged_row_count == 3


def test_fetched_at_stamped_from_now_on_all_new_rows() -> None:
    # Every row the orchestrator BUILDS this run has fetched_at == now,
    # not a fresh wall-clock reading per iteration.
    bq = FakeBQClient(candidate_set={100, 101})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (200, _ratelimit_headers(), _body_200("Python")),
            101: (404, _ratelimit_headers(), b""),
        }
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    fresh_rows = [r for r in bq.loaded_rows if r.repo_id in {100, 101}]
    assert len(fresh_rows) == 2, (
        f"expected fresh rows for 100 and 101; got {fresh_rows!r}"
    )
    for row in fresh_rows:
        assert row.fetched_at == _NOW, (
            f"row {row.repo_id} fetched_at={row.fetched_at!r} != {_NOW!r}"
        )
