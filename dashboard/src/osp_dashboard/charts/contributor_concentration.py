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
    raise NotImplementedError


def _empty_figure(message: str) -> go.Figure:
    """Return a figure that displays `message` as an annotation.

    Same shape as the trending / language-share empty-figure helpers.
    """
    raise NotImplementedError
