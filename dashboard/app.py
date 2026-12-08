"""oss-pulse Streamlit dashboard entry point.

Four charts, one per mart (data_contract.md §6). The data source
flips between mock (fixture CSV) and live (BigQuery) via the
`OSP_DASHBOARD_MODE` env var — default `mock`, cutover sets `live`.

Run locally:
    streamlit run dashboard/app.py

Open http://localhost:8501 in a browser.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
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


@st.cache_data(ttl=3600)
def _load_trending_mart() -> pd.DataFrame:
    """Load mart_trending_repos for the latest `as_of_date`.

    Cached with ``ttl=3600`` to match data_contract.md §6.1's "load each
    mart once per refresh, cached for an hour." The data source is
    chosen at process start via `get_data_source()` — mock (fixture
    CSV) by default, live (BigQuery) when `OSP_DASHBOARD_MODE=live`.
    """
    source = get_data_source()
    return source.load_mart(
        "mart_trending_repos",
        as_of_date=_latest_snapshot_date().date(),
    )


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
    identically.
    """
    source = get_data_source()
    return source.load_mart(
        "mart_contributor_concentration",
        as_of_date=_latest_snapshot_date().date(),
    )


@st.cache_data(ttl=3600)
def _load_time_of_day_mart() -> pd.DataFrame:
    """Load mart_time_of_day_activity (non-snapshot — no `as_of_date`)."""
    source = get_data_source()
    return source.load_mart("mart_time_of_day_activity")


def main() -> None:
    st.set_page_config(page_title="oss-pulse", layout="wide")

    st.title("oss-pulse")
    st.caption(
        "Hourly ELT pipeline over public GitHub Archive events. "
        "Charts answer the four README questions; this preview uses "
        "fixture data until the cutover."
    )

    st.header("Trending repos this week")
    st.write(
        "Repos with the largest week-over-week increase in stars, PRs "
        "opened, and PRs merged (data_contract.md §5.3)."
    )

    df_trending = _load_trending_mart()
    st.plotly_chart(trending_chart(df_trending), width="stretch")

    # Sentinel for AppTest: appears after `plotly_chart`, so it's only
    # rendered when the chart succeeded. Lets the integration test
    # assert "chart rendered" without inspecting the chart element
    # itself (AppTest's typed accessors don't cover `plotly_chart`).
    st.caption(f"Rendered {len(df_trending)} rows from the fixture.")

    st.header("Language contributor share, month over month")
    st.write(
        "Share of unique contributors (PR openers + mergers) touching "
        "each language (data_contract.md §5.4)."
    )

    df_language = _load_language_share_mart()
    st.plotly_chart(language_share_chart(df_language), width="stretch")
    st.caption(f"Rendered {len(df_language)} rows from the fixture.")

    st.header("Contributor concentration per repo")
    st.write(
        "Gini coefficient of PR-opener distribution over the trailing "
        "90 days, one point per repo (data_contract.md §5.5). High "
        "Gini + many openers = concentrated work in a busy repo; "
        "low Gini + few openers = small-but-balanced project."
    )

    df_concentration = _load_concentration_mart()
    st.plotly_chart(contributor_concentration_chart(df_concentration), width="stretch")
    st.caption(f"Rendered {len(df_concentration)} rows from the fixture.")

    st.header("Time-of-day activity patterns")
    st.write(
        "Distribution of PRs opened, PRs merged, issues opened, and "
        "stars by hour of day (UTC), split by primary language "
        "(data_contract.md §5.6). A rough geography proxy — European "
        "and American working-hours peaks will show up here."
    )

    df_time = _load_time_of_day_mart()
    st.plotly_chart(time_of_day_chart(df_time), width="stretch")
    st.caption(f"Rendered {len(df_time)} rows from the fixture.")


if __name__ == "__main__":
    main()
