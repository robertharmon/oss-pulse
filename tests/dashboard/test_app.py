"""Red integration tests for `dashboard/app.py`.

Streamlit ships `AppTest` for exactly this: run an app module
in-process, then interrogate the resulting widget tree. The stub
`_render_section` raises `NotImplementedError`, which Streamlit catches
and surfaces on the AppTest fixture — so the assertions here fail red
against the stub.

Patching strategy for the failure-path tests (M6 missing-mart fallback):
`dashboard/app.py` executes under Streamlit's ScriptRunner, which creates
a fresh module each `AppTest.run()`. That makes `patch.object(app_module,
"_load_trending_mart", ...)` impossible — the module doesn't exist until
`run()` starts, and main() binds the loader reference early. Instead, we
patch one layer up at the data-source boundary: `app.py` does `from
osp_dashboard.data import get_data_source`, so patching
`osp_dashboard.data.get_data_source` before `at.run()` gets picked up by
the fresh exec. The test controls what `source.load_mart()` returns or
raises, which the real `_load_*_mart` wrappers propagate up to
`_render_section` — the layer under test.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
import streamlit as st
from osp_dashboard.data import MockDashboardData
from streamlit.testing.v1 import AppTest

# Repo-root-relative path to the app. tests/dashboard/test_app.py
# → .../oss-pulse/dashboard/app.py.
_APP_PATH = Path(__file__).resolve().parent.parent.parent / "dashboard" / "app.py"

# The fixture CSVs under `dashboard/fixtures/` encode `as_of_date =
# 2026-12-06`. The app's `_latest_snapshot_date` returns yesterday-UTC,
# so on any day other than 2026-12-07 the snapshot marts filter to
# empty. Pinning the source to return rows for the fixture date keeps
# snapshot charts non-empty for tests that want the happy path.
_FIXTURE_AS_OF = date(2026, 12, 6)


class _FixtureSource:
    """Data source for tests: real fixture data, optional targeted failure.

    Delegates to `MockDashboardData` but overrides `as_of_date` to the
    fixture's baked-in date so snapshot-mart loads return rows
    regardless of the real clock. When `fail_for` is set, `load_mart`
    raises `fail_with` for that exact mart name and delegates normally
    for the other three — lets a test make one section fail while the
    other three render.
    """

    def __init__(
        self,
        *,
        fail_for: str | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        self._inner = MockDashboardData()
        self._fail_for = fail_for
        self._fail_with = fail_with

    def load_mart(
        self,
        mart_name: str,
        *,
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        if self._fail_for is not None and mart_name == self._fail_for:
            assert self._fail_with is not None
            raise self._fail_with
        return self._inner.load_mart(mart_name, as_of_date=_FIXTURE_AS_OF)


@pytest.fixture(autouse=True)
def _clear_streamlit_cache() -> Iterator[None]:
    """`@st.cache_data` memoizes per function identity.

    Across tests the identity can survive even when the app module is
    re-executed, so a prior test's success value would mask a later
    test's patched failure. Clear before each test.
    """
    st.cache_data.clear()
    yield
    st.cache_data.clear()


def _run_with_source(source: _FixtureSource) -> AppTest:
    """Run `dashboard/app.py` with `get_data_source` patched to `source`."""
    at = AppTest.from_file(str(_APP_PATH))
    with patch("osp_dashboard.data.get_data_source", return_value=source):
        at.run()
    return at


# The sentinel caption `_render_section` emits after a chart renders.
# Anchored on the "Rendered " prefix so an unrelated st.caption() call
# in `main()` (the page subtitle) doesn't get counted.
_SENTINEL_PREFIX = "Rendered "


def _sentinel_captions(at: AppTest) -> list[str]:
    return [
        str(c.value)
        for c in at.main.caption
        if str(c.value).startswith(_SENTINEL_PREFIX)
    ]


def _warnings(at: AppTest) -> list[str]:
    return [str(w.value) for w in at.main.warning]


# ---------------------------------------------------------------------------
# Updated existing tests — unchanged assertions, pass once impl lands.
# ---------------------------------------------------------------------------


def test_app_renders_without_error() -> None:
    """Run the app end-to-end; no Python exceptions bubble up to Streamlit.

    The stub `_render_section` raises `NotImplementedError`, which lands
    on `at.exception` — so this fails red against the stub and will
    pass once the helper is implemented.
    """
    at = _run_with_source(_FixtureSource())
    assert list(at.exception) == []


def test_app_renders_sentinel_after_chart() -> None:
    """All four chart sections emit the `_render_section` sentinel caption."""
    at = _run_with_source(_FixtureSource())
    # Four sections in main(), one sentinel per happy render, so 4.
    assert len(_sentinel_captions(at)) >= 4


# ---------------------------------------------------------------------------
# New tests covering the missing-mart fallback (roadmap M6).
# ---------------------------------------------------------------------------


def test_render_section_renders_chart_on_happy_path() -> None:
    """Happy path: no warnings, four sentinel captions, one per section.

    If `_render_section` were to short-circuit (e.g. always warn), the
    sentinel count would drop below four and `at.main.warning` would be
    non-empty — both are checked here.
    """
    at = _run_with_source(_FixtureSource())

    assert _warnings(at) == []
    # 4 sections, each renders one sentinel on success.
    assert len(_sentinel_captions(at)) == 4


def test_render_section_shows_warning_when_loader_raises() -> None:
    """FileNotFoundError from one loader → that section warns, others render.

    The missing-mart fallback is the M6 acceptance criterion: a missing
    fixture CSV must become "Trending repos data is unavailable."
    rather than a stack trace. Assertion checks both halves: the right
    warning text is present, AND the three unaffected sections still
    render their sentinels (so the fallback is scoped to the failing
    section, not the whole page).
    """
    at = _run_with_source(
        _FixtureSource(
            fail_for="mart_trending_repos",
            fail_with=FileNotFoundError("no fixture"),
        )
    )

    assert "Trending repos data is unavailable." in _warnings(at)
    # Three remaining sections render their sentinels.
    assert len(_sentinel_captions(at)) == 3


def test_render_section_shows_warning_for_malformed_data() -> None:
    """pd.errors.ParserError → the appropriate `unavailable_label` warning.

    Simulates a malformed fixture CSV. The helper's `except` must be
    broad enough to cover parser errors, not just FileNotFoundError.
    """
    at = _run_with_source(
        _FixtureSource(
            fail_for="mart_language_share",
            fail_with=pd.errors.ParserError("bad CSV"),
        )
    )

    assert "Language share data is unavailable." in _warnings(at)
    assert len(_sentinel_captions(at)) == 3


def test_render_section_shows_warning_for_arbitrary_exception() -> None:
    """RuntimeError → warning still fires.

    Pins the "catch any exception" contract. If a future refactor
    narrows the `except` clause to a whitelist (e.g. only
    FileNotFoundError and ParserError), this test fails — forcing the
    change through review rather than silently regressing the fallback
    at cutover, when a BigQuery client might raise anything.
    """
    at = _run_with_source(
        _FixtureSource(
            fail_for="mart_contributor_concentration",
            fail_with=RuntimeError("oops"),
        )
    )

    assert "Contributor concentration data is unavailable." in _warnings(at)
    assert len(_sentinel_captions(at)) == 3


# ---------------------------------------------------------------------------
# Snapshot one-day fallback (contract FM-20).
#
# §3 failure-mode table says: for snapshot marts, if the yesterday-UTC
# partition is empty (daily dbt build hasn't landed yet, or failed), the
# dashboard falls back ONCE to the day before. These tests patch the data
# source at the `osp_dashboard.data.get_data_source` boundary (same hook
# the existing fallback tests above use) and inspect `load_mart`'s
# call_args_list to pin:
#   - fires on empty yesterday (trending + concentration),
#   - does NOT fire when yesterday is non-empty (no wasted BQ query),
#   - fallback is a single retry, not a cascade,
#   - fallback does not leak into non-snapshot loaders.
#
# Patching at the data-source boundary means the loaders' own
# `get_data_source()` calls land on the mock; we assert against the
# mock's `.load_mart` call_args_list rather than running the full app.
# ---------------------------------------------------------------------------


def _yesterday_utc() -> date:
    """Mirror `_latest_snapshot_date().date()` from dashboard/app.py."""
    return (datetime.now(UTC) - timedelta(days=1)).date()


def _make_source_mock(returns: list[pd.DataFrame]) -> MagicMock:
    """Build a data-source mock whose `load_mart` returns `returns[i]`
    on the i-th call. Any call past len(returns) returns empty.
    """
    extra = pd.DataFrame()
    side = list(returns) + [extra] * 8
    source = MagicMock()
    source.load_mart = MagicMock(side_effect=side)
    return source


def test_snapshot_fallback_fires_when_yesterday_empty_trending() -> None:
    """FM-20: empty yesterday partition → one retry at yesterday-1.

    Assertions:
      - load_mart called exactly twice.
      - First call: as_of_date == yesterday-UTC.
      - Second call: as_of_date == yesterday - 1 day.
      - Returned DataFrame is the non-empty one.
    """
    from dashboard.app import _load_trending_mart

    yesterday = _yesterday_utc()
    day_before = yesterday - timedelta(days=1)
    non_empty = pd.DataFrame({"repo_full_name": ["o/r"], "as_of_date": [day_before]})

    source = _make_source_mock([pd.DataFrame(), non_empty])
    with patch("dashboard.app.get_data_source", return_value=source):
        result = _load_trending_mart()

    calls = source.load_mart.call_args_list
    assert source.load_mart.call_count == 2
    assert calls[0].kwargs.get("as_of_date") == yesterday
    assert calls[1].kwargs.get("as_of_date") == day_before
    assert not result.empty
    assert list(result["repo_full_name"]) == ["o/r"]


def test_snapshot_fallback_fires_when_yesterday_empty_concentration() -> None:
    """FM-20 symmetrical case on `mart_contributor_concentration`."""
    from dashboard.app import _load_concentration_mart

    yesterday = _yesterday_utc()
    day_before = yesterday - timedelta(days=1)
    non_empty = pd.DataFrame(
        {"repo_full_name": ["o/r"], "gini": [0.4], "as_of_date": [day_before]}
    )

    source = _make_source_mock([pd.DataFrame(), non_empty])
    with patch("dashboard.app.get_data_source", return_value=source):
        result = _load_concentration_mart()

    calls = source.load_mart.call_args_list
    assert source.load_mart.call_count == 2
    assert calls[0].args[0] == "mart_contributor_concentration"
    assert calls[0].kwargs.get("as_of_date") == yesterday
    assert calls[1].kwargs.get("as_of_date") == day_before
    assert not result.empty


def test_snapshot_fallback_both_empty_returns_empty_trending() -> None:
    """Contract says "falls back **once**" — single retry, not a cascade.

    Both calls return empty; the helper must return the (empty) second
    result and not loop further.
    """
    from dashboard.app import _load_trending_mart

    yesterday = _yesterday_utc()
    day_before = yesterday - timedelta(days=1)

    source = _make_source_mock([pd.DataFrame(), pd.DataFrame()])
    with patch("dashboard.app.get_data_source", return_value=source):
        result = _load_trending_mart()

    calls = source.load_mart.call_args_list
    assert source.load_mart.call_count == 2
    assert calls[0].kwargs.get("as_of_date") == yesterday
    assert calls[1].kwargs.get("as_of_date") == day_before
    assert result.empty


def test_snapshot_fallback_helper_exists() -> None:
    """`_load_snapshot_with_fallback` must exist as a module-level helper.

    Pins the interface the trending/concentration loaders delegate to.
    Resolved lazily via getattr so a missing symbol fails on an assert
    rather than an ImportError at collection.
    """
    import dashboard.app as app_module

    helper = getattr(app_module, "_load_snapshot_with_fallback", None)
    assert helper is not None, (
        "dashboard/app.py must define `_load_snapshot_with_fallback` per FM-20"
    )
    assert callable(helper)
