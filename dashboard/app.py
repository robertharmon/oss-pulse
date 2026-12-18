"""oss-pulse Streamlit dashboard entry point.

Four charts, one per mart (data_contract.md §6). The data source
flips between mock (fixture CSV) and live (BigQuery) via the
`OSP_DASHBOARD_MODE` env var — default `mock`, cutover sets `live`.

Run locally:
    streamlit run dashboard/app.py

Open http://localhost:8501 in a browser.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pandas as pd

# plotly ships no py.typed marker.
import plotly.graph_objects as go  # type: ignore[import-untyped]
import streamlit as st
from osp_dashboard.charts.contributor_concentration import (
    contributor_concentration_chart,
)
from osp_dashboard.charts.language_share import language_share_chart
from osp_dashboard.charts.time_of_day import time_of_day_chart
from osp_dashboard.charts.trending import trending_chart
from osp_dashboard.data import get_data_source


def _latest_snapshot_date() -> datetime:
    """Return the latest `as_of_date` the dashboard asks for.

    Python-computed literal — no `CURRENT_DATE()` (cost_model §4.4).
    Yesterday UTC, since the daily dbt build at 01:30 UTC produces
    the previous day's partition.

    Note for mock mode: the fixture's `as_of_date` is `2026-12-06`.
    If your current yesterday-UTC differs, the Mock data layer's
    date filter will return an empty DataFrame and the chart shows
    "No trending data available". Update the fixture dates, or at
    cutover the BigQuery data path will have real partitions for
    whatever "yesterday" is at that time.
    """
    return datetime.now(UTC) - timedelta(days=1)


def _load_snapshot_with_fallback(mart_name: str) -> pd.DataFrame:
    """Load a snapshot mart for yesterday-UTC; fall back once to the day
    before (contract FM-20) if the yesterday partition is empty.

    The daily dbt build runs at 01:30 UTC; a dashboard hit before that
    (or during a failed build) would otherwise show "No data available"
    for the whole day until the next build. FM-20 promises a single
    retry to the day-before partition — not a cascade, which would mask
    extended outages.
    """
    source = get_data_source()
    yesterday = _latest_snapshot_date().date()
    df = source.load_mart(mart_name, as_of_date=yesterday)
    if df.empty:
        day_before = yesterday - timedelta(days=1)
        df = source.load_mart(mart_name, as_of_date=day_before)
    return df


@st.cache_data(ttl=3600)
def _load_trending_mart() -> pd.DataFrame:
    """Load mart_trending_repos for the latest `as_of_date`.

    Cached with ``ttl=3600`` to match data_contract.md §6.1's "load each
    mart once per refresh, cached for an hour." The data source is
    chosen at process start via `get_data_source()` — mock (fixture
    CSV) by default, live (BigQuery) when `OSP_DASHBOARD_MODE=live`.
    Falls back once to the day-before partition per FM-20.
    """
    return _load_snapshot_with_fallback("mart_trending_repos")


@st.cache_data(ttl=3600)
def _load_language_share_mart() -> pd.DataFrame:
    """Load mart_language_share (non-snapshot — no `as_of_date`)."""
    source = get_data_source()
    return source.load_mart("mart_language_share")


@st.cache_data(ttl=3600)
def _load_concentration_mart() -> pd.DataFrame:
    """Load mart_contributor_concentration for the latest `as_of_date`.

    Snapshot mart; same `as_of_date` as the trending chart so the
    fixture-date caveat in `_latest_snapshot_date`'s docstring applies
    identically. Falls back once to the day-before partition per FM-20.
    """
    return _load_snapshot_with_fallback("mart_contributor_concentration")


@st.cache_data(ttl=3600)
def _load_time_of_day_mart() -> pd.DataFrame:
    """Load mart_time_of_day_activity (non-snapshot — no `as_of_date`)."""
    source = get_data_source()
    return source.load_mart("mart_time_of_day_activity")


def _render_section(
    *,
    header: str,
    description: str,
    loader: Callable[[], pd.DataFrame],
    chart_fn: Callable[[pd.DataFrame], go.Figure],
    unavailable_label: str,
) -> None:
    """Render one chart section with graceful fallback on load failure.

    Renders the header and description, calls ``loader()`` to get the
    mart DataFrame, calls ``chart_fn(df)`` to get the Plotly figure,
    and renders chart + sentinel caption. If the loader raises (missing
    fixture CSV, malformed CSV, BigQuery error at cutover), the section
    renders ``st.warning`` with ``unavailable_label`` instead — no stack
    trace, no empty chart, no silent failure.

    Catching at the UI boundary is a deliberate exception to the
    pipeline-wide fail-fast philosophy (DECISIONS §6): the dashboard
    serves humans, so a missing mart should degrade gracefully rather
    than crash the page.

    Satisfies roadmap M6's "a missing mart shows 'data unavailable'
    instead of a stack trace" criterion.
    """
    st.header(header)
    st.write(description)

    try:
        df = loader()
    except Exception:  # UI boundary; graceful degradation per docstring.
        st.warning(f"{unavailable_label} is unavailable.")
        return

    st.plotly_chart(chart_fn(df), width="stretch")
    # Sentinel for AppTest: appears after plotly_chart, so it's only
    # rendered when the chart succeeded. See tests/dashboard/test_app.py.
    st.caption(f"Rendered {len(df)} rows from the fixture.")


def main() -> None:
    st.set_page_config(page_title="oss-pulse", layout="wide")

    st.title("oss-pulse")
    st.caption(
        "Hourly ELT pipeline over public GitHub Archive events. "
        "Charts answer the four README questions; this preview uses "
        "fixture data until the cutover."
    )

    _render_section(
        header="Trending repos this week",
        description=(
            "Repos with the largest week-over-week increase in stars, PRs "
            "opened, and PRs merged (data_contract.md §5.3)."
        ),
        loader=_load_trending_mart,
        chart_fn=trending_chart,
        unavailable_label="Trending repos data",
    )

    _render_section(
        header="Language contributor share, month over month",
        description=(
            "Share of unique contributors (PR openers + mergers) touching "
            "each language (data_contract.md §5.4)."
        ),
        loader=_load_language_share_mart,
        chart_fn=language_share_chart,
        unavailable_label="Language share data",
    )

    _render_section(
        header="Contributor concentration per repo",
        description=(
            "Gini coefficient of PR-opener distribution over the trailing "
            "90 days, one point per repo (data_contract.md §5.5). High "
            "Gini + many openers = concentrated work in a busy repo; "
            "low Gini + few openers = small-but-balanced project."
        ),
        loader=_load_concentration_mart,
        chart_fn=contributor_concentration_chart,
        unavailable_label="Contributor concentration data",
    )

    _render_section(
        header="Time-of-day activity patterns",
        description=(
            "Distribution of PRs opened, PRs merged, issues opened, and "
            "stars by hour of day (UTC), split by primary language "
            "(data_contract.md §5.6). A rough geography proxy — European "
            "and American working-hours peaks will show up here."
        ),
        loader=_load_time_of_day_mart,
        chart_fn=time_of_day_chart,
        unavailable_label="Time-of-day data",
    )


if __name__ == "__main__":
    main()
