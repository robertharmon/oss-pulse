"""Trending repos chart (README Q1, data_contract.md §5.3).

Pure DataFrame → Plotly Figure. The caller — `app.py` or a test —
owns loading the mart; this module just renders.

Input shape: a DataFrame with the columns `data_contract.md` §5.3
promises. The columns this chart reads:
- `repo_name` (STRING, display)
- `stars_delta_wow` (INT64; sort key)
- `prs_opened_delta_wow` (INT64)
- `prs_merged_delta_wow` (INT64)

Output: a horizontal grouped bar chart of the top-N repos by
`stars_delta_wow`, one bar per metric. Sort order matches the
README's "biggest WoW increase" framing.
"""

from __future__ import annotations

import pandas as pd

# plotly ships no py.typed marker as of 5.x; types-plotly stubs exist
# as a third-party package but we'd rather not add one for a module
# we touch once per chart.
import plotly.graph_objects as go  # type: ignore[import-untyped]

# Default top-N — ten rows comfortably fits one screen without
# scrolling, and more than ten diminishing-return bars don't help
# answer "who's trending."
_DEFAULT_TOP_N = 10

# Deltas rendered as three bars per repo. Order matters: sort key
# first (stars), then PRs opened, then PRs merged. Matches the README
# question's order.
_DELTA_COLUMNS: tuple[tuple[str, str], ...] = (
    ("stars_delta_wow", "Stars (WoW)"),
    ("prs_opened_delta_wow", "PRs opened (WoW)"),
    ("prs_merged_delta_wow", "PRs merged (WoW)"),
)


def trending_chart(df: pd.DataFrame, *, top_n: int = _DEFAULT_TOP_N) -> go.Figure:
    """Build a grouped horizontal bar chart of the top-N trending repos.

    Behavior:
    - Filters to the top `top_n` rows by `stars_delta_wow` descending
      (first available delta column if `stars_delta_wow` is missing).
    - Renders one grouped bar per repo per available delta column
      (`stars_delta_wow`, `prs_opened_delta_wow`, `prs_merged_delta_wow`),
      all as week-over-week deltas.
    - Biggest bar at the top of the horizontal chart (Plotly renders
      the first row at the bottom by default, so the top row by sort
      key ends up on the bottom unless the frame is reversed).
    - Empty DataFrame → returns an empty figure with a "No trending
      data available" annotation, does not raise.
    - DataFrame without any of the three delta columns → returns an
      empty figure with a "No delta columns to render" annotation.

    Raises:
        KeyError — if `repo_name` is missing (we can't label bars
        without it).
    """
    if df.empty:
        return _empty_figure("No trending data available")

    if "repo_name" not in df.columns:
        raise KeyError("trending_chart: input DataFrame must have a 'repo_name' column")

    available_deltas = [
        (col, label) for col, label in _DELTA_COLUMNS if col in df.columns
    ]
    if not available_deltas:
        return _empty_figure("No delta columns to render")

    primary_sort_key, _ = available_deltas[0]
    top = df.nlargest(top_n, primary_sort_key).iloc[::-1]
    # ``nlargest`` gives us the top rows in descending order of the
    # sort key; the ``[::-1]`` flip puts the biggest bar at the top of
    # the horizontal chart (Plotly renders the first row at the bottom
    # by default).

    fig = go.Figure()
    for col, label in available_deltas:
        fig.add_trace(
            go.Bar(
                name=label,
                y=top["repo_name"],
                x=top[col],
                orientation="h",
            )
        )

    fig.update_layout(
        title=f"Trending repos — week-over-week delta (top {top_n})",
        barmode="group",
        xaxis_title="Δ in the last 7 days vs. prior 7 days",
        yaxis_title=None,
        legend_title=None,
        height=max(400, 40 * len(top) + 100),
        margin={"l": 0, "r": 0, "t": 60, "b": 40},
    )
    return fig


def _empty_figure(message: str) -> go.Figure:
    """Return a figure that displays `message` as an annotation.

    Used for empty-data and missing-column cases so the dashboard
    shows something meaningful rather than a blank canvas.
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
