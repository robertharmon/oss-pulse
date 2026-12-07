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
    raise NotImplementedError


def _empty_figure(message: str) -> go.Figure:
    """Return a figure that displays `message` as an annotation.

    Same shape as the trending chart's empty-figure helper.
    """
    raise NotImplementedError
