"""oss-pulse Streamlit dashboard entry point.

Four charts, one per mart (data_contract.md §6). This first version
renders the trending-repos chart from a fixture CSV so the app is
reviewable before dev BigQuery lands. A follow-up PR adds the real
BigQuery data layer and flips the fixture read behind an env-var
toggle (`OSP_DASHBOARD_MODE=live`).

Run locally:
    streamlit run dashboard/app.py

Open http://localhost:8501 in a browser.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st
from osp_dashboard.charts.trending import trending_chart

# Repo-relative; works whether the app is launched from the repo root
# or from `dashboard/`.
_FIXTURES_DIR = Path(__file__).parent / "fixtures"


@st.cache_data(ttl=3600)
def _load_trending_fixture() -> pd.DataFrame:
    """Load the trending-repos fixture.

    Cached with ``ttl=3600`` to match data_contract.md §6.1's "load each
    mart once per refresh, cached for an hour." The live-BigQuery
    version in the follow-up PR replaces this body; the cache wrapper
    and its signature stay.
    """
    return pd.read_csv(_FIXTURES_DIR / "mart_trending_repos.csv")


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

    df = _load_trending_fixture()
    fig = trending_chart(df)
    st.plotly_chart(fig, width="stretch")

    # Sentinel for AppTest: appears after `plotly_chart`, so it's only
    # rendered when the chart succeeded. Lets the integration test
    # assert "chart rendered" without inspecting the chart element
    # itself (AppTest's typed accessors don't cover `plotly_chart`).
    st.caption(f"Rendered {len(df)} rows from the fixture.")


if __name__ == "__main__":
    main()
