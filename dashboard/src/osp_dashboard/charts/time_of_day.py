"""Time-of-day activity chart (README Q4, data_contract.md §5.6).

Pure DataFrame -> Plotly Figure. 2x2 grid of heatmaps, one per
`event_type_bucket` (pr_opened, pr_merged, issue_opened, star).
Each heatmap: y = `language`, x = `hour_of_day` (0-23 UTC), cell =
`event_count_30d`.

Input shape: a DataFrame with the columns `data_contract.md` §5.6
promises. The columns this chart reads:
- `language` (STRING; `(unknown)` for NULL)
- `hour_of_day` (INT64, 0-23)
- `event_type_bucket` (STRING in {pr_opened, pr_merged,
  issue_opened, star})
- `event_count_30d` (INT64)

Design choice: four small heatmaps rather than one heatmap + a
selectbox. Keeps `app.py` state-free (matches the other three
charts) and gives the viewer all four buckets in one glance.
"""

from __future__ import annotations

import pandas as pd

# plotly ships no py.typed marker.
import plotly.graph_objects as go  # type: ignore[import-untyped]
from plotly.subplots import make_subplots  # type: ignore[import-untyped]

# Ordered so each subplot's row/column position is fixed. Reading
# order: PRs on top, issues + stars below.
_BUCKET_LAYOUT: tuple[tuple[str, str, int, int], ...] = (
    ("pr_opened", "PRs opened", 1, 1),
    ("pr_merged", "PRs merged", 1, 2),
    ("issue_opened", "Issues opened", 2, 1),
    ("star", "Stars", 2, 2),
)

_HOURS: tuple[int, ...] = tuple(range(24))


def time_of_day_chart(df: pd.DataFrame) -> go.Figure:
    """Build a 2x2 grid of heatmaps of hour-of-day activity by language.

    Behavior:
    - One heatmap per `event_type_bucket` in the fixed 2x2 layout
      above.
    - Each heatmap: rows = distinct languages (alphabetical), columns
      = hours 0-23, cell value = `event_count_30d` for that
      (language, hour, bucket).
    - Missing (language, hour) cells render as 0 (Plotly's default).
    - Empty DataFrame -> annotated empty figure (single pane, not a
      grid).
    - Missing any of the four required columns -> annotated empty
      figure (does not raise).
    """
    if df.empty:
        return _empty_figure("No time-of-day data available")

    required = {"language", "hour_of_day", "event_type_bucket", "event_count_30d"}
    if not required.issubset(df.columns):
        return _empty_figure("No required columns to render")

    languages = sorted(df["language"].unique())

    fig = make_subplots(
        rows=2,
        cols=2,
        subplot_titles=[title for _, title, _, _ in _BUCKET_LAYOUT],
        shared_xaxes=False,
        shared_yaxes=False,
    )

    for bucket, _title, row, col in _BUCKET_LAYOUT:
        sub = df[df["event_type_bucket"] == bucket]
        pivot = sub.pivot_table(
            index="language",
            columns="hour_of_day",
            values="event_count_30d",
            aggfunc="sum",
            fill_value=0,
        ).reindex(index=languages, columns=list(_HOURS), fill_value=0)
        fig.add_trace(
            go.Heatmap(
                z=pivot.values,
                x=list(_HOURS),
                y=languages,
                coloraxis="coloraxis",
                hovertemplate=(
                    "Language: %{y}<br>"
                    "Hour (UTC): %{x}<br>"
                    "Events (30d): %{z}<extra></extra>"
                ),
            ),
            row=row,
            col=col,
        )

    fig.update_layout(
        title="Time-of-day activity by language (30d, UTC)",
        coloraxis={"colorscale": "Viridis"},
        margin={"l": 0, "r": 0, "t": 80, "b": 40},
        height=600,
    )
    for i in range(1, 5):
        suffix = "" if i == 1 else str(i)
        fig.update_layout(
            **{
                f"xaxis{suffix}": {"title": "Hour (UTC)", "dtick": 3},
                f"yaxis{suffix}": {"title": "Language"},
            }
        )
    return fig


def _empty_figure(message: str) -> go.Figure:
    """Return a figure that displays `message` as an annotation.

    Same shape as the other charts' empty-figure helpers.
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
