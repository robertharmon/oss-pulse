"""Red unit tests for ``osp_dashboard.charts.language_share``.

Covers README Q2 ("share of unique contributors touching each language,
month over month") and the ``mart_language_share`` shape promised by
``docs/data_contract.md`` §5.4. Pure DataFrame -> Figure; no I/O here.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest
from osp_dashboard.charts.language_share import _empty_figure, language_share_chart

_FIXTURE_CSV = (
    Path(__file__).resolve().parent.parent.parent
    / "dashboard"
    / "fixtures"
    / "mart_language_share.csv"
)

# Cumulative share_pct across the three fixture months (hand-summed from
# the CSV; see dashboard/fixtures/mart_language_share.csv):
#   Python       25.0 + 25.0 + 25.0 = 75.0
#   TypeScript   18.0 + 19.0 + 20.0 = 57.0
#   JavaScript   15.2 + 14.0 + 13.0 = 42.2
#   (unknown)    13.8 + 12.8 + 12.0 = 38.6
#   Rust         11.0 + 12.0 + 13.0 = 36.0
#   Go            9.0 +  9.0 +  9.0 = 27.0
#   Java          8.0 +  7.0 +  6.0 = 21.0
#   C++           5.0 +  5.0 +  5.0 = 15.0
#   Ruby          3.0 +  3.0 +  3.0 =  9.0
#   PHP           2.4 +  2.1 +  2.0 =  6.5
# Top three by cumulative share:
_TOP_1 = "Python"
_TOP_2 = "TypeScript"
_TOP_3 = "JavaScript"


def _fixture_df() -> pd.DataFrame:
    return pd.read_csv(_FIXTURE_CSV, parse_dates=["month"])


def _trace_names(fig: go.Figure) -> list[str]:
    return [trace.name for trace in fig.data]


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------


def test_language_share_chart_returns_plotly_figure_with_top_n_traces() -> None:
    """Full fixture, default top_n=8: Figure whose traces include the top-3 langs."""
    df = _fixture_df()

    fig = language_share_chart(df)

    assert isinstance(fig, go.Figure)
    # Default `_DEFAULT_TOP_N = 8`; ten distinct languages in the fixture,
    # so the chart clips to no more than eight traces.
    assert len(fig.data) <= 8
    names = _trace_names(fig)
    for lang in (_TOP_1, _TOP_2, _TOP_3):
        assert lang in names


def test_language_share_chart_clips_to_top_n() -> None:
    """top_n=3 keeps exactly the three top-cumulative-share languages."""
    df = _fixture_df()

    fig = language_share_chart(df, top_n=3)

    assert len(fig.data) == 3
    assert set(_trace_names(fig)) == {_TOP_1, _TOP_2, _TOP_3}


def test_language_share_chart_sorts_traces_by_cumulative_share_desc() -> None:
    """Highest cumulative share (Python @ 75.0) sits first in legend order."""
    df = _fixture_df()

    fig = language_share_chart(df, top_n=3)

    assert fig.data[0].name == _TOP_1


def test_language_share_chart_trace_shape_is_per_month_lines_and_markers() -> None:
    """One (x, y) pair per fixture month, plotted as lines + markers."""
    df = _fixture_df()

    fig = language_share_chart(df)

    python_trace = next(t for t in fig.data if t.name == _TOP_1)
    # Three distinct months in the fixture (2026-10, 2026-11, 2026-12).
    assert len(python_trace.x) == 3
    assert len(python_trace.y) == 3
    assert "lines" in python_trace.mode
    assert "markers" in python_trace.mode


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_language_share_chart_empty_dataframe_returns_annotated_figure() -> None:
    """Empty DataFrame -> empty figure with the documented annotation."""
    fig = language_share_chart(pd.DataFrame())

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No language share data available" in annotation_texts


@pytest.mark.parametrize(
    "missing",
    ["month", "language", "share_pct"],
)
def test_language_share_chart_missing_required_column_returns_annotated_figure(
    missing: str,
) -> None:
    """A frame missing any of the three required columns is unrenderable."""
    cols = {
        "month": pd.to_datetime(["2026-10-01", "2026-11-01"]),
        "language": ["Python", "Python"],
        "share_pct": [25.0, 25.0],
    }
    del cols[missing]
    df = pd.DataFrame(cols)

    fig = language_share_chart(df)

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No required columns to render" in annotation_texts


# ---------------------------------------------------------------------------
# _empty_figure private helper
# ---------------------------------------------------------------------------


def test_empty_figure_carries_message_as_annotation() -> None:
    """_empty_figure: trace-less Figure whose annotation is the message, axes hidden."""
    fig = _empty_figure("hello")

    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "hello" in annotation_texts
    # Hidden axes: both xaxis and yaxis report `visible=False`.
    assert fig.layout.xaxis.visible is False
    assert fig.layout.yaxis.visible is False
