"""Red unit tests for ``osp_dashboard.charts.trending``.

Covers README Q1 ("Which repos had the biggest WoW increase in stars,
PRs opened, and PRs merged?") and the ``mart_trending_repos`` shape
promised by ``docs/data_contract.md`` §5.3. Pure DataFrame → Figure;
no I/O here.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest
from osp_dashboard.charts.trending import _empty_figure, trending_chart

_FIXTURE_CSV = (
    Path(__file__).resolve().parent.parent.parent
    / "dashboard"
    / "fixtures"
    / "mart_trending_repos.csv"
)

# Pretty labels promised by the module's `_DELTA_COLUMNS` constant;
# duplicated here so a rename on the module side turns these tests red
# (per CLAUDE testing litmus: delete one line of behavior, a test fails).
_STARS_LABEL = "Stars (WoW)"
_PRS_OPENED_LABEL = "PRs opened (WoW)"
_PRS_MERGED_LABEL = "PRs merged (WoW)"

# Top-5-by-stars_delta_wow from the fixture (hand-sorted from the CSV):
#   anthropic/claude-code  312
#   ollama/ollama          245
#   langchain-ai/langchain 189
#   apache/airflow         167
#   dbt-labs/dbt-core      152
_TOP_REPO = "anthropic/claude-code"


def _fixture_df() -> pd.DataFrame:
    return pd.read_csv(_FIXTURE_CSV)


def _trace_names(fig: go.Figure) -> list[str]:
    return [trace.name for trace in fig.data]


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------


def test_trending_chart_returns_plotly_figure_with_three_traces() -> None:
    """Full fixture, default top_n: a Figure with one trace per delta column."""
    df = _fixture_df()

    fig = trending_chart(df)

    assert isinstance(fig, go.Figure)
    # Three delta columns in the module's `_DELTA_COLUMNS` → three traces.
    assert len(fig.data) == 3
    assert _trace_names(fig) == [_STARS_LABEL, _PRS_OPENED_LABEL, _PRS_MERGED_LABEL]
    # Top row by stars_delta_wow (312) must appear on the y-axis somewhere.
    stars_trace_y = list(fig.data[0].y)
    assert _TOP_REPO in stars_trace_y
    # Grouped (not stacked) bars: README Q1 compares three metrics side-by-side.
    assert fig.layout.barmode == "group"


def test_trending_chart_clips_to_top_n() -> None:
    """top_n=5 on a 20-row frame keeps exactly 5 values per trace."""
    base = _fixture_df()
    # Pad to 20 rows by duplicating the fixture with distinct repo names
    # (the 15-row CSV is one short of 20).
    extra = base.head(5).copy()
    extra["repo_name"] = extra["repo_name"].astype(str) + "-dup"
    df = pd.concat([base, extra], ignore_index=True)
    assert len(df) == 20  # sanity: setup is what we expect

    fig = trending_chart(df, top_n=5)

    for trace in fig.data:
        assert len(trace.y) == 5


def test_trending_chart_places_top_row_at_chart_top() -> None:
    """Plotly renders a horizontal bar's first y-value at the BOTTOM,
    so the top row (by stars_delta_wow) should be the LAST y-value."""
    df = _fixture_df()

    fig = trending_chart(df, top_n=5)

    for trace in fig.data:
        # Last element renders at the top of a horizontal Plotly bar chart.
        assert list(trace.y)[-1] == _TOP_REPO


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_trending_chart_empty_dataframe_returns_annotated_figure() -> None:
    """Empty DataFrame → empty figure with the documented annotation."""
    fig = trending_chart(pd.DataFrame())

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No trending data available" in annotation_texts


def test_trending_chart_no_delta_columns_returns_annotated_figure() -> None:
    """A frame with `repo_name` but zero delta columns is unrenderable."""
    df = pd.DataFrame(
        {
            "repo_name": ["foo/bar", "baz/qux"],
            "as_of_date": ["2026-12-06", "2026-12-06"],
        }
    )

    fig = trending_chart(df)

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No delta columns to render" in annotation_texts


def test_trending_chart_missing_repo_name_raises_keyerror() -> None:
    """Without `repo_name` there's no label axis; the docstring promises KeyError."""
    df = pd.DataFrame(
        {
            "stars_delta_wow": [10, 20],
            "prs_opened_delta_wow": [1, 2],
            "prs_merged_delta_wow": [1, 2],
        }
    )

    with pytest.raises(KeyError, match="repo_name"):
        trending_chart(df)


# ---------------------------------------------------------------------------
# Subset of delta columns available
# ---------------------------------------------------------------------------


def test_trending_chart_only_stars_delta_present() -> None:
    """Only `stars_delta_wow` present → one trace, labeled Stars (WoW)."""
    df = pd.DataFrame(
        {
            "repo_name": ["foo/bar", "baz/qux", "a/b"],
            "stars_delta_wow": [100, 200, 50],
        }
    )

    fig = trending_chart(df)

    assert len(fig.data) == 1
    assert fig.data[0].name == _STARS_LABEL


def test_trending_chart_only_prs_opened_delta_present() -> None:
    """Only `prs_opened_delta_wow` present → one trace, labeled PRs opened (WoW).

    Also exercises the docstring's "first available delta column if
    `stars_delta_wow` is missing" sort fallback.
    """
    df = pd.DataFrame(
        {
            "repo_name": ["foo/bar", "baz/qux", "a/b"],
            "prs_opened_delta_wow": [5, 20, 10],
        }
    )

    fig = trending_chart(df)

    assert len(fig.data) == 1
    assert fig.data[0].name == _PRS_OPENED_LABEL


# ---------------------------------------------------------------------------
# _empty_figure private helper
# ---------------------------------------------------------------------------


def test_empty_figure_carries_message_as_annotation() -> None:
    """_empty_figure's only job: a trace-less Figure whose annotation is the message."""
    fig = _empty_figure("hello")

    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "hello" in annotation_texts
