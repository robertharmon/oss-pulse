"""Contributor-concentration chart (README Q3, data_contract.md §5.5).

Pure DataFrame -> Plotly Figure. Scatter plot: each repo is a point,
x = `distinct_pr_openers_90d` (log scale so cpython and torvalds/linux
can share a frame), y = `gini`, hover shows the repo name and the
underlying counts. Reveals the "many contributors but concentrated
work" vs. "few contributors doing most of it" regions at a glance.

Input shape: a DataFrame with the columns `data_contract.md` §5.5
promises. The columns this chart reads:
- `repo_name` (STRING, hover label)
- `distinct_pr_openers_90d` (INT64, x-axis)
- `gini` (FLOAT64, 0-1, y-axis)
- `total_prs_opened_90d` (INT64, hover extra)
"""

from __future__ import annotations

import pandas as pd

# plotly ships no py.typed marker.
import plotly.graph_objects as go  # type: ignore[import-untyped]


def contributor_concentration_chart(df: pd.DataFrame) -> go.Figure:
    """Build a scatter plot of Gini vs. number of PR openers per repo.

    Behavior:
    - One point per repo. Hover shows `repo_name`,
      `distinct_pr_openers_90d`, `total_prs_opened_90d`, and `gini`.
    - x-axis log-scaled (`distinct_pr_openers_90d` ranges over orders
      of magnitude in realistic data).
    - y-axis fixed to 0-1 (Gini range per contract §5.5).
    - Empty DataFrame -> annotated empty figure.
    - Missing any of the four required columns -> annotated empty
      figure (does not raise).
    """
    if df.empty:
        return _empty_figure("No contributor concentration data available")

    required = {"repo_name", "distinct_pr_openers_90d", "gini", "total_prs_opened_90d"}
    if not required.issubset(df.columns):
        return _empty_figure("No required columns to render")

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=df["distinct_pr_openers_90d"],
            y=df["gini"],
            mode="markers",
            text=df["repo_name"],
            customdata=df[["total_prs_opened_90d"]].to_numpy(),
            hovertemplate=(
                "<b>%{text}</b><br>"
                "PR openers (90d): %{x}<br>"
                "Total PRs opened (90d): %{customdata[0]}<br>"
                "Gini: %{y:.2f}<extra></extra>"
            ),
            marker={"size": 10},
        )
    )

    fig.update_layout(
        title="Contributor concentration — Gini vs. distinct PR openers (90d)",
        xaxis_title="Distinct PR openers (90d, log scale)",
        yaxis_title="Gini coefficient",
        xaxis={"type": "log"},
        yaxis={"range": [0, 1]},
        margin={"l": 0, "r": 0, "t": 60, "b": 40},
    )
    return fig


def _empty_figure(message: str) -> go.Figure:
    """Return a figure that displays `message` as an annotation.

    Same shape as the trending / language-share empty-figure helpers.
    """
    fig = go.Figure()
    fig.update_layout(
        annotations=[
            {
                "text": message,
                "xref": "paper",
                "yref": "paper",
                "x": 0.5,
                "y": 0.5,
                "showarrow": False,
                "font": {"size": 16},
            }
        ],
        xaxis={"visible": False},
        yaxis={"visible": False},
        height=200,
    )
    return fig
