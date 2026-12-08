"""Red unit tests for ``osp_dashboard.charts.time_of_day``.

Covers README Q4 ("time-of-day activity patterns") and the
``mart_time_of_day_activity`` shape promised by ``docs/data_contract.md``
§5.6. Pure DataFrame -> Figure; no I/O here beyond loading the fixture.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest
from osp_dashboard.charts.time_of_day import (
    _empty_figure,
    time_of_day_chart,
)

_FIXTURE_CSV = (
    Path(__file__).resolve().parent.parent.parent
    / "dashboard"
    / "fixtures"
    / "mart_time_of_day_activity.csv"
)

# Fixture: 5 languages x 24 hours x 4 buckets = 480 rows.
_FIXTURE_LANGUAGES_SORTED = ["Go", "JavaScript", "Python", "Rust", "TypeScript"]


def _fixture_df() -> pd.DataFrame:
    return pd.read_csv(_FIXTURE_CSV)


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------


def test_time_of_day_chart_returns_four_heatmap_traces() -> None:
    """Full fixture: exactly 4 traces, all heatmaps (one per bucket)."""
    df = _fixture_df()

    fig = time_of_day_chart(df)

    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 4
    for trace in fig.data:
        assert trace.type == "heatmap"


def test_time_of_day_chart_subplot_grid_has_four_panels() -> None:
    """make_subplots(rows=2, cols=2) creates xaxis/xaxis2/xaxis3/xaxis4."""
    df = _fixture_df()

    fig = time_of_day_chart(df)

    for axis in ("xaxis", "xaxis2", "xaxis3", "xaxis4"):
        assert hasattr(fig.layout, axis)
        assert fig.layout[axis] is not None
    for axis in ("yaxis", "yaxis2", "yaxis3", "yaxis4"):
        assert hasattr(fig.layout, axis)
        assert fig.layout[axis] is not None


def test_time_of_day_chart_heatmap_axes_cover_24_hours_and_5_languages() -> None:
    """Each heatmap: x has 24 hours, y has 5 languages."""
    df = _fixture_df()

    fig = time_of_day_chart(df)

    for trace in fig.data:
        assert len(trace.x) == 24
        assert len(trace.y) == 5


def test_time_of_day_chart_y_axis_is_languages_alphabetical() -> None:
    """y = languages sorted alphabetically (per docstring)."""
    df = _fixture_df()

    fig = time_of_day_chart(df)

    for trace in fig.data:
        assert list(trace.y) == _FIXTURE_LANGUAGES_SORTED


def test_time_of_day_chart_pr_opened_bucket_has_midday_peak() -> None:
    """At least one heatmap trace carries pr_opened data.

    Fixture pattern (see dashboard/fixtures/mart_time_of_day_activity.csv):
    pr_opened event_count_30d peaks in the 10-16 UTC range for Python
    (e.g., values well above the 0-5 UTC trough). We identify the
    pr_opened trace by matching the Python row's hourly z-values against
    the fixture, then assert midday > early-morning on that trace.
    """
    df = _fixture_df()

    fig = time_of_day_chart(df)

    # Expected pr_opened Python row, hours 0-23, from the fixture.
    expected_pr_opened_python = (
        df[(df["event_type_bucket"] == "pr_opened") & (df["language"] == "Python")]
        .sort_values("hour_of_day")["event_count_30d"]
        .tolist()
    )
    assert len(expected_pr_opened_python) == 24

    python_row_idx = _FIXTURE_LANGUAGES_SORTED.index("Python")
    pr_opened_matches: list[go.Heatmap] = []
    for trace in fig.data:
        python_row = list(trace.z[python_row_idx])
        if python_row == expected_pr_opened_python:
            pr_opened_matches.append(trace)

    assert len(pr_opened_matches) == 1, (
        "Expected exactly one heatmap trace whose Python row matches the "
        "fixture's pr_opened values."
    )
    row = list(pr_opened_matches[0].z[python_row_idx])
    # Midday (10-16 UTC) should dominate the pre-dawn trough (0-5 UTC).
    assert max(row[10:17]) > max(row[0:6])


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_time_of_day_chart_empty_dataframe_returns_annotated_figure() -> None:
    """Empty DataFrame -> empty figure with the documented annotation."""
    fig = time_of_day_chart(pd.DataFrame())

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No time-of-day data available" in annotation_texts


@pytest.mark.parametrize(
    "missing",
    ["language", "hour_of_day", "event_type_bucket", "event_count_30d"],
)
def test_time_of_day_chart_missing_column_returns_annotated_figure(
    missing: str,
) -> None:
    """A frame missing any of the four required columns is unrenderable."""
    cols: dict[str, list[object]] = {
        "language": ["Python", "Go"],
        "hour_of_day": [10, 11],
        "event_type_bucket": ["pr_opened", "pr_merged"],
        "event_count_30d": [100, 50],
    }
    del cols[missing]
    df = pd.DataFrame(cols)

    fig = time_of_day_chart(df)

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No required columns to render" in annotation_texts


# ---------------------------------------------------------------------------
# _empty_figure private helper
# ---------------------------------------------------------------------------


def test_empty_figure_carries_message_as_annotation() -> None:
    """_empty_figure: trace-less Figure whose annotation is the message, axes hidden."""
    fig = _empty_figure("x")

    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "x" in annotation_texts
    assert fig.layout.xaxis.visible is False
    assert fig.layout.yaxis.visible is False
