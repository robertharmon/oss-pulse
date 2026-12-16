"""Red tests for ``osp_language.run_once.run_language_once``.

Covers the weekly one-execution contract described in
``language_lookup/src/osp_language/run_once.py``:

- ``RunReport`` shape (``outcome``, ``repos_attempted``, ``repos_cached``,
  ``repos_skipped``, ``merged_row_count``, ``started_at``, ``finished_at``).
- BQ call sequence: ``fetch_repo_set_since`` → ``fetch_existing_cache`` →
  ``drop_table`` → ``load_cache_rows`` → ``swap_staging_to_cache`` →
  ``drop_table`` (drop runs twice: defensive clear before load, cleanup
  after swap — see OPEN_LOOPS "Language-lookup orchestrator doesn't drop
  staging at start").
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
    Clock,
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


def test_bq_call_sequence_includes_drop_at_start_and_end() -> None:
    # One candidate with a cacheable (200) response → the full six-call
    # sequence runs, in the documented order. The orchestrator drops the
    # staging table BEFORE loading it (defensive cleanup of any stale
    # table left by a prior crashed run between load_cache_rows and the
    # final drop_table — see OPEN_LOOPS "Language-lookup orchestrator
    # doesn't drop staging at start") and AGAIN after the swap.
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
        "drop_table",
        "load_cache_rows",
        "swap_staging_to_cache",
        "drop_table",
    ]


def test_drop_staging_called_at_start_before_load() -> None:
    # Pins the OPEN_LOOPS fix: a prior prod run that crashed between
    # load_cache_rows (WRITE_APPEND) and the final drop_table leaves a
    # stale staging table. The next run's WRITE_APPEND would then stack
    # the new merged rows on top of the stale ones, and the CREATE OR
    # REPLACE TABLE ... AS SELECT * FROM __staging swap would ship
    # duplicates — violating data_contract.md §5.7's one-row-per-repo_id
    # grain. The orchestrator must therefore drop staging BEFORE loading
    # it (drop_table is DROP TABLE IF EXISTS, so idempotent on a fresh
    # run) in addition to the post-swap cleanup drop.
    bq = FakeBQClient(candidate_set={100})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={100: (200, _ratelimit_headers(), _body_200("Python"))}
    )

    report = _call_run_once(bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert bq.call_log.count("drop_table") == 2, (
        f"expected drop_table exactly twice (once at start, once after"
        f" swap); got call_log={bq.call_log!r}"
    )
    first_drop_idx = bq.call_log.index("drop_table")
    load_idx = bq.call_log.index("load_cache_rows")
    swap_idx = bq.call_log.index("swap_staging_to_cache")
    # Second drop_table is the one AFTER the first; find it by searching
    # from after the first.
    last_drop_idx = bq.call_log.index("drop_table", first_drop_idx + 1)
    assert first_drop_idx < load_idx, (
        f"first drop_table must precede load_cache_rows;"
        f" first_drop_idx={first_drop_idx}, load_idx={load_idx},"
        f" call_log={bq.call_log!r}"
    )
    assert last_drop_idx > swap_idx, (
        f"second drop_table must follow swap_staging_to_cache;"
        f" last_drop_idx={last_drop_idx}, swap_idx={swap_idx},"
        f" call_log={bq.call_log!r}"
    )
    assert bq.call_log == [
        "fetch_repo_set_since",
        "fetch_existing_cache",
        "drop_table",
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


# =============================================================================
# Clock-seam tests (ADR 0006 §3 pacing, §3 step 4 task-timeout, §5 FM-16
# 3-strike 429 bailout). The current ``run_language_once`` impl ignores
# ``clock`` entirely, so every test below fails against the stubs commit:
# pacing-sleep assertions find an empty ``sleep_calls``, timeout-break
# assertions see ``outcome == "success"`` instead of ``"timed_out"``, and
# 429-bailout assertions see the loop run every repo and complete normally.
# =============================================================================


@dataclass
class FakeClock:
    """Structural ``Clock`` with manual + opt-in auto-advance.

    - ``current`` is the clock's "wall time"; ``now()`` returns it.
    - ``auto_advance`` is a per-``now()`` tick; the clock returns the
      pre-tick value and then advances. Pacing tests set it to zero so
      time only moves when ``sleep_until`` says it does; the task-timeout
      test uses a non-zero tick to walk elapsed time past the grace
      boundary.
    - ``sleep_calls`` records every ``sleep_until`` target in order so
      pacing tests can assert the orchestrator asked for the right pause.
    - ``advance(seconds)`` lets a test drive time independently of
      ``now()`` / ``sleep_until`` when it needs a specific schedule.
    """

    current: datetime
    auto_advance: timedelta = timedelta(0)
    sleep_calls: list[datetime] = field(default_factory=list)
    now_calls: list[datetime] = field(default_factory=list)

    def now(self) -> datetime:
        snapshot = self.current
        self.now_calls.append(snapshot)
        self.current = self.current + self.auto_advance
        return snapshot

    def sleep_until(self, target: datetime) -> None:
        self.sleep_calls.append(target)
        if target > self.current:
            self.current = target

    def advance(self, seconds: float) -> None:
        self.current = self.current + timedelta(seconds=seconds)


def _call_run_once_with_clock(
    *,
    clock: FakeClock,
    now: datetime = _NOW,
    config: RunConfig | None = None,
    bq_client: FakeBQClient | None = None,
    github_fetcher: FakeGitHubFetcher | None = None,
) -> RunReport | None:
    """Sibling of ``_call_run_once`` that threads a ``clock`` through.

    Same ``NotImplementedError`` → ``None`` sentinel so the first
    assertion in each test is what fails.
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
            clock=cast(Clock, clock),
        )
    except NotImplementedError:
        return None


# -----------------------------------------------------------------------------
# Per-request pacing (ADR 0006 §3 "per-request pacing"; threshold = 50
# via ``should_pause``; sleep target = ``reset_at + 2 s``).
# -----------------------------------------------------------------------------


def test_pacing_sleeps_once_when_remaining_at_threshold() -> None:
    # Two cacheable repos. The FIRST response reports remaining == 50,
    # hitting the pacing threshold → orchestrator must sleep until
    # reset_at + 2s before fetching the second. The second response is
    # comfortably above the threshold, so no further sleep.
    #
    # Hand arithmetic:
    #   reset_at           = _NOW + 1h  (from _ratelimit_headers)
    #   expected sleep tgt = reset_at + 2s = _NOW + 1h + 2s
    reset_at = _NOW + timedelta(hours=1)
    expected_target = reset_at + timedelta(seconds=2)
    low_headers = _ratelimit_headers(remaining=50)
    ok_headers = _ratelimit_headers(remaining=5000)

    bq = FakeBQClient(candidate_set={100, 200})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (200, low_headers, _body_200("Python")),
            200: (200, ok_headers, _body_200("Go")),
        }
    )
    clock = FakeClock(current=_NOW)
    # Budget far larger than the pacing sleep so the sleep-driven jump in
    # ``clock.current`` can't trip the task-timeout break on the next
    # iteration (default 3600s budget + 300s grace gives a 3300s cutoff
    # the 3602s post-sleep elapsed would cross). 24h budget with the same
    # 300s grace keeps the cutoff comfortably above the sleep target so
    # this test isolates pacing from timeout behavior.
    cfg = RunConfig(
        source_fqn=_SOURCE_FQN,
        cache_fqn=_CACHE_FQN,
        staging_fqn=_STAGING_FQN,
        labels=dict(_LABELS),
        cutoff_days=90,
        task_budget_seconds=24 * 3600,
        timeout_grace_seconds=300,
    )

    report = _call_run_once_with_clock(
        clock=clock, config=cfg, bq_client=bq, github_fetcher=gh
    )

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert clock.sleep_calls == [expected_target], (
        f"expected one sleep to {expected_target!r} after the remaining=50"
        f" response; got {clock.sleep_calls!r}"
    )
    # Pin the run completed normally — the pacing sleep didn't accidentally
    # push the loop past the task-budget cutoff and surface as timed_out.
    assert report.outcome == "success", (
        f"expected outcome='success' with 24h budget; got {report.outcome!r}"
    )
    assert report.repos_attempted == 2
    assert report.repos_cached == 2


def test_pacing_does_not_sleep_when_remaining_above_threshold() -> None:
    # Two cacheable repos, both with remaining well above 50 → no sleep
    # at all. should_pause's threshold is 50 (strict <=), so remaining
    # == 51 is already safe.
    bq = FakeBQClient(candidate_set={100, 200})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (200, _ratelimit_headers(remaining=51), _body_200("Python")),
            200: (200, _ratelimit_headers(remaining=200), _body_200("Go")),
        }
    )
    clock = FakeClock(current=_NOW)

    report = _call_run_once_with_clock(clock=clock, bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert clock.sleep_calls == [], (
        f"no sleep expected when remaining > 50; got {clock.sleep_calls!r}"
    )
    # Red against stubs: current impl ignores `clock`, so `now()` is
    # never called. A real pacing impl has to consult the clock at least
    # once per repo (post-fetch rate-limit check) + once at run start.
    assert len(clock.now_calls) > 0, (
        "orchestrator should consult clock.now() when a clock is provided"
    )


def test_429_response_does_not_trigger_primary_reset_pacing_sleep() -> None:
    # ADR 0006 §5 FM-16: a 429 (secondary rate-limit) gets exponential
    # backoff — NOT a sleep driven by the primary ``X-RateLimit-Reset``
    # header. Even when ``remaining`` is at/below the pacing threshold,
    # the orchestrator must skip the pacing block on a 429 response.
    #
    # Setup: 3 candidates all returning 429 with remaining=50 (below the
    # should_pause threshold). Default config → 3-strike bailout fires on
    # iter 3 with outcome='rate_limited'. If the pacing block ran on any
    # of the pre-break iterations the sleep_calls list would be non-empty.
    bq = FakeBQClient(candidate_set={100, 200, 300})
    low_headers = _ratelimit_headers(remaining=50)
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (429, low_headers, b""),
            200: (429, low_headers, b""),
            300: (429, low_headers, b""),
        }
    )
    clock = FakeClock(current=_NOW)

    report = _call_run_once_with_clock(clock=clock, bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    # The load-bearing assertion: no pacing sleep ever recorded, despite
    # remaining=50 on every response. 429 takes the exponential-backoff
    # path, not the primary-reset pacing path.
    assert clock.sleep_calls == [], (
        f"429 responses must not drive a primary-reset pacing sleep;"
        f" got {clock.sleep_calls!r}"
    )
    # Pin the surrounding behavior so a future impl that short-circuits
    # 429 before incrementing the streak also fails this test.
    assert report.outcome == "rate_limited", (
        f"expected outcome='rate_limited' after 3 consecutive 429s;"
        f" got {report.outcome!r}"
    )
    assert report.repos_attempted == 3


# -----------------------------------------------------------------------------
# Task-timeout break (ADR 0006 §3 step 4).
# -----------------------------------------------------------------------------


def test_task_timeout_break_sets_outcome_and_pending_count() -> None:
    # 5 new candidates (all 200). FakeClock auto_advance = 30s per now()
    # call; budget = 60s, grace = 10s → cutoff at elapsed >= 50s.
    #
    # Hand arithmetic (clock returns snapshot then advances by 30s):
    #   start:              now() -> t0,      current = t0+30, started_at = t0
    #   after fetch #1 (100): now() -> t0+30, current = t0+60
    #                         elapsed = 30 < 50 → continue
    #   after fetch #2 (200): now() -> t0+60, current = t0+90
    #                         elapsed = 60 >= 50 → break
    #   fetches performed = 2 (repo_ids 100 and 200 — prioritize sorts
    #                         the new bucket by repo_id ascending)
    #   repos_pending     = 5 - 2 = 3 (300, 400, 500 unreached)
    bq = FakeBQClient(candidate_set={100, 200, 300, 400, 500})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            rid: (200, _ratelimit_headers(remaining=5000), _body_200("Python"))
            for rid in (100, 200, 300, 400, 500)
        }
    )
    clock = FakeClock(current=_NOW, auto_advance=timedelta(seconds=30))
    cfg = RunConfig(
        source_fqn=_SOURCE_FQN,
        cache_fqn=_CACHE_FQN,
        staging_fqn=_STAGING_FQN,
        labels=dict(_LABELS),
        cutoff_days=90,
        task_budget_seconds=60,
        timeout_grace_seconds=10,
    )

    report = _call_run_once_with_clock(
        clock=clock, config=cfg, bq_client=bq, github_fetcher=gh
    )

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.outcome == "timed_out", (
        f"expected outcome='timed_out'; got {report.outcome!r}"
    )
    # 2 reached + 3 unreached = 5 total candidates.
    assert report.repos_attempted == 2
    assert report.repos_pending == 3
    assert report.repos_attempted + report.repos_pending == 5
    # Staging write + swap + drop still run — untouched existing rows
    # (none here) and the two new rows land atomically. drop_table runs
    # twice: once before load (defensive clear of any stale staging) and
    # once after swap (cleanup).
    assert bq.call_log.count("load_cache_rows") == 1
    assert bq.call_log.count("swap_staging_to_cache") == 1
    assert bq.call_log.count("drop_table") == 2
    # Only the first 2 repos (sorted) got fetched.
    assert gh.calls == [100, 200]


def test_task_timeout_always_fetches_at_least_first_repo() -> None:
    # Budget check runs AFTER each fetch (ADR 0006 §3 step 4; "stop
    # fetching" after the grace window is hit). Even if the very first
    # now() reading already puts the clock past the cutoff, the loop
    # must have fetched the first repo first — the check is post-fetch.
    #
    # Setup: budget = 10s, grace = 0s → cutoff at elapsed >= 10s. Auto
    # advance = 30s per now() call, so AFTER fetch #1 elapsed = 30 >= 10
    # and the loop breaks. 2 candidates → attempted = 1, pending = 1.
    bq = FakeBQClient(candidate_set={100, 200})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (200, _ratelimit_headers(remaining=5000), _body_200("Python")),
            200: (200, _ratelimit_headers(remaining=5000), _body_200("Go")),
        }
    )
    clock = FakeClock(current=_NOW, auto_advance=timedelta(seconds=30))
    cfg = RunConfig(
        source_fqn=_SOURCE_FQN,
        cache_fqn=_CACHE_FQN,
        staging_fqn=_STAGING_FQN,
        labels=dict(_LABELS),
        cutoff_days=90,
        task_budget_seconds=10,
        timeout_grace_seconds=0,
    )

    report = _call_run_once_with_clock(
        clock=clock, config=cfg, bq_client=bq, github_fetcher=gh
    )

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.outcome == "timed_out"
    assert report.repos_attempted == 1, (
        "first repo is always fetched; budget check happens after, not before"
    )
    assert report.repos_pending == 1
    assert gh.calls == [100]


# -----------------------------------------------------------------------------
# 3-consecutive-429 bailout (ADR 0006 §5 FM-16 "Per-repo 429 (secondary)").
# -----------------------------------------------------------------------------


def test_three_consecutive_429s_exit_cleanly_as_rate_limited() -> None:
    # 4 candidates all returning 429 (secondary rate-limit; remaining
    # above the pacing threshold so should_pause doesn't fire — this
    # keeps the FakeClock from auto-advancing on a pacing sleep, so the
    # test isolates the strike counter). After the 3rd 429 the loop must
    # break; the 4th repo never gets fetched.
    #
    # Hand arithmetic:
    #   repos_attempted = 3
    #   repos_skipped   = 3
    #   repos_cached    = 0
    #   repos_pending   = 4 - 3 = 1
    bq = FakeBQClient(candidate_set={100, 200, 300, 400})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            rid: (429, _ratelimit_headers(remaining=5000), b"")
            for rid in (100, 200, 300, 400)
        }
    )
    clock = FakeClock(current=_NOW)

    report = _call_run_once_with_clock(clock=clock, bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.outcome == "rate_limited", (
        f"expected outcome='rate_limited'; got {report.outcome!r}"
    )
    assert report.repos_attempted == 3
    assert report.repos_skipped == 3
    assert report.repos_cached == 0
    assert report.repos_pending == 1
    # Prioritize sorts new-bucket repos by repo_id ascending.
    assert gh.calls == [100, 200, 300], (
        f"loop should have stopped before the 4th repo; got {gh.calls!r}"
    )
    # Swap + drop still run per ADR 0006 §5 ("the swap / drop still run
    # so untouched existing rows carry forward via the merge"). drop_table
    # runs twice: once before load (defensive clear of any stale staging)
    # and once after swap (cleanup).
    assert bq.call_log.count("load_cache_rows") == 1
    assert bq.call_log.count("swap_staging_to_cache") == 1
    assert bq.call_log.count("drop_table") == 2


def test_non_429_response_resets_the_429_streak() -> None:
    # Five candidates with response pattern [429, 429, 200, 429, 429].
    # The 200 at position 3 resets the streak from 2 back to 0. Two more
    # 429s afterwards bring the streak back to 2 — never 3 — so the
    # loop runs to completion.
    #
    # Hand arithmetic:
    #   repos_attempted = 5
    #   repos_cached    = 1   (the 200 at repo 300)
    #   repos_skipped   = 4   (four 429s)
    #   outcome         = "success"
    bq = FakeBQClient(candidate_set={100, 200, 300, 400, 500})
    headers = _ratelimit_headers(remaining=5000)
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (429, headers, b""),
            200: (429, headers, b""),
            300: (200, headers, _body_200("Python")),
            400: (429, headers, b""),
            500: (429, headers, b""),
        }
    )
    clock = FakeClock(current=_NOW)

    report = _call_run_once_with_clock(clock=clock, bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.outcome == "success", (
        f"a 200 between 429s resets the streak; got {report.outcome!r}"
    )
    assert report.repos_attempted == 5
    assert report.repos_cached == 1
    assert report.repos_skipped == 4
    assert gh.calls == [100, 200, 300, 400, 500]
    # Red against stubs: current impl ignores `clock` entirely. A real
    # streak-tracking impl still consults the clock each iteration for
    # the budget check, even on a run that completes successfully.
    assert len(clock.now_calls) > 0, (
        "orchestrator should consult clock.now() when a clock is provided"
    )


@pytest.mark.parametrize("reset_status", [200, 404, 403, 500])
def test_any_non_429_status_resets_the_streak(reset_status: int) -> None:
    # Streak reset is "any non-429", not "only 200". 403, 404, 500 all
    # reset too. Pattern: [429, 429, <reset_status>, 429, 429] — 5
    # candidates, no bailout, loop completes.
    headers = _ratelimit_headers(remaining=5000)
    # 200 needs a JSON body with a 'language' key; other statuses can
    # use an empty body.
    reset_body = _body_200("Python") if reset_status == 200 else b""
    bq = FakeBQClient(candidate_set={100, 200, 300, 400, 500})
    gh = FakeGitHubFetcher(
        responses_by_repo_id={
            100: (429, headers, b""),
            200: (429, headers, b""),
            300: (reset_status, headers, reset_body),
            400: (429, headers, b""),
            500: (429, headers, b""),
        }
    )
    clock = FakeClock(current=_NOW)

    report = _call_run_once_with_clock(clock=clock, bq_client=bq, github_fetcher=gh)

    assert isinstance(report, RunReport), (
        "run_language_once stub should return a RunReport; got None"
    )
    assert report.outcome == "success", (
        f"non-429 status {reset_status} should reset the 429 streak;"
        f" got outcome={report.outcome!r}"
    )
    assert report.repos_attempted == 5
    assert gh.calls == [100, 200, 300, 400, 500]
    # Red against stubs: current impl ignores `clock`. Any streak-aware
    # impl still uses the clock per iteration for the budget check.
    assert len(clock.now_calls) > 0, (
        "orchestrator should consult clock.now() when a clock is provided"
    )
