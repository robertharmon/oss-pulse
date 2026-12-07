"""Language-share chart (README Q2, data_contract.md §5.4).

Pure DataFrame → Plotly Figure. One line per language, x-axis =
month, y-axis = `share_pct` (0-100). Top-N by cumulative share so
long-tail languages don't crowd the chart.

Input shape: a DataFrame with the columns `data_contract.md` §5.4
promises. The columns this chart reads:
- `month` (DATE; first of month)
- `language` (STRING; `(unknown)` for NULL)
- `share_pct` (FLOAT64; 0-100)

Output: a line chart with a trace per top-N language. The README's
question — "share of unique contributors touching each language,
month over month" — is really about trends, so lines over bars.
"""

from __future__ import annotations

import pandas as pd

# plotly ships no py.typed marker as of 5.x; stubs live in a separate
# third-party package we haven't added.
import plotly.graph_objects as go  # type: ignore[import-untyped]

# Default top-N. Eight distinct colours is the ceiling before the
# chart gets hard to read; most mart queries will have more languages
# than that.
_DEFAULT_TOP_N = 8


def language_share_chart(df: pd.DataFrame, *, top_n: int = _DEFAULT_TOP_N) -> go.Figure:
    """Build a per-language line chart of month-over-month contributor share.

    Behavior:
    - Keeps the top `top_n` languages by cumulative `share_pct`
      across all months in the frame; everything else is dropped.
    - Renders one trace per kept language, x = `month`, y =
      `share_pct`. Lines + markers so single-month points remain
      visible.
    - Sorts traces by cumulative share descending so the most-active
      language sits at the top of the legend.
    - Empty DataFrame → returns an empty figure with a "No language
      share data available" annotation.
    - DataFrame missing any of the three required columns → returns
      an empty figure with a "No required columns to render"
      annotation (does not raise).
    """
    if df.empty:
        return _empty_figure("No language share data available")

    required = {"month", "language", "share_pct"}
    if not required.issubset(df.columns):
        return _empty_figure("No required columns to render")

    # Cumulative share per language → pick top-N → keep that ordering
    # for trace insertion so the legend reads most-active first.
    totals = (
        df.groupby("language")["share_pct"]
        .sum()
        .sort_values(ascending=False)
        .head(top_n)
    )
    kept_languages = list(totals.index)

    fig = go.Figure()
    for language in kept_languages:
        sub = df[df["language"] == language].sort_values("month")
        fig.add_trace(
            go.Scatter(
                name=language,
                x=sub["month"],
                y=sub["share_pct"],
                mode="lines+markers",
            )
        )

    fig.update_layout(
        title=f"Language contributor share — top {len(kept_languages)}",
        xaxis_title="Month",
        yaxis_title="Share of contributors (%)",
        legend_title="Language",
        hovermode="x unified",
        margin={"l": 0, "r": 0, "t": 60, "b": 40},
    )
    return fig


def _empty_figure(message: str) -> go.Figure:
    """Return a figure that displays `message` as an annotation.

    Same shape as the trending chart's empty-figure helper.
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
