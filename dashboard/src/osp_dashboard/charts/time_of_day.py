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

# Ordered so each subplot's row/column position is fixed. Reading
# order: PRs on top, issues + stars below.
_BUCKET_LAYOUT: tuple[tuple[str, str, int, int], ...] = (
    ("pr_opened", "PRs opened", 1, 1),
    ("pr_merged", "PRs merged", 1, 2),
    ("issue_opened", "Issues opened", 2, 1),
    ("star", "Stars", 2, 2),
)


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
    raise NotImplementedError


def _empty_figure(message: str) -> go.Figure:
    """Return a figure that displays `message` as an annotation.

    Same shape as the other charts' empty-figure helpers.
    """
    raise NotImplementedError
