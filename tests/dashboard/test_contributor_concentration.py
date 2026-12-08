"""Red unit tests for ``osp_dashboard.charts.contributor_concentration``.

Covers README Q3 ("contributor concentration per repo") and the
``mart_contributor_concentration`` shape promised by
``docs/data_contract.md`` §5.5. Pure DataFrame -> Figure; no I/O here.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go  # type: ignore[import-untyped]
import pytest
from osp_dashboard.charts.contributor_concentration import (
    _empty_figure,
    contributor_concentration_chart,
)

_FIXTURE_CSV = (
    Path(__file__).resolve().parent.parent.parent
    / "dashboard"
    / "fixtures"
    / "mart_contributor_concentration.csv"
)

# Spot-check row from the fixture (see
# dashboard/fixtures/mart_contributor_concentration.csv, line 2):
#   anthropic/claude-code,2026-12-06,214,1842,0.54
_SPOT_REPO = "anthropic/claude-code"
_SPOT_OPENERS = 214
_SPOT_GINI = 0.54


def _fixture_df() -> pd.DataFrame:
    return pd.read_csv(_FIXTURE_CSV, parse_dates=["as_of_date"])


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------


def test_contributor_concentration_chart_returns_single_scatter_trace() -> None:
    """Full fixture: one Scatter trace, 15 points, markers-only mode."""
    df = _fixture_df()

    fig = contributor_concentration_chart(df)

    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 1
    trace = fig.data[0]
    assert trace.mode == "markers"
    # Fixture has 15 data rows.
    assert len(trace.x) == 15
    assert len(trace.y) == 15


def test_contributor_concentration_chart_maps_openers_to_x_and_gini_to_y() -> None:
    """x = distinct_pr_openers_90d, y = gini (per docstring §Behavior)."""
    df = _fixture_df()

    fig = contributor_concentration_chart(df)
    trace = fig.data[0]

    xs = list(trace.x)
    ys = list(trace.y)
    # anthropic/claude-code: openers=214, gini=0.54
    assert _SPOT_OPENERS in xs
    idx = xs.index(_SPOT_OPENERS)
    assert ys[idx] == pytest.approx(_SPOT_GINI)


def test_contributor_concentration_chart_xaxis_is_log_scaled() -> None:
    """x-axis uses log scale (docstring: 'x-axis log-scaled')."""
    df = _fixture_df()

    fig = contributor_concentration_chart(df)

    assert fig.layout.xaxis.type == "log"


def test_contributor_concentration_chart_yaxis_range_is_zero_to_one() -> None:
    """y-axis (Gini) is clamped to [0, 1] per contract §5.5."""
    df = _fixture_df()

    fig = contributor_concentration_chart(df)

    y_range = fig.layout.yaxis.range
    assert y_range is not None
    assert list(y_range) == [0, 1]


def test_contributor_concentration_chart_hover_carries_repo_name() -> None:
    """Hover text (text / hovertext / hovertemplate) includes repo_name."""
    df = _fixture_df()

    fig = contributor_concentration_chart(df)
    trace = fig.data[0]

    # Implementer may use any string-ish attribute. Gather and search.
    candidates: list[str] = []
    for attr in ("text", "hovertext", "hovertemplate"):
        value = getattr(trace, attr, None)
        if value is None:
            continue
        if isinstance(value, str):
            candidates.append(value)
        else:
            # Array-like (tuple/list/ndarray) of per-point strings.
            try:
                candidates.extend(str(v) for v in value)
            except TypeError:
                candidates.append(str(value))

    assert any(_SPOT_REPO in c for c in candidates), (
        f"Expected {_SPOT_REPO!r} to appear in one of "
        f"trace.text/hovertext/hovertemplate; got {candidates!r}"
    )


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_contributor_concentration_chart_empty_dataframe_returns_annotated_figure() -> (
    None
):
    """Empty DataFrame -> empty figure with the documented annotation."""
    fig = contributor_concentration_chart(pd.DataFrame())

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No contributor concentration data available" in annotation_texts


@pytest.mark.parametrize(
    "missing",
    ["repo_name", "distinct_pr_openers_90d", "gini", "total_prs_opened_90d"],
)
def test_contributor_concentration_chart_missing_column_returns_annotated_figure(
    missing: str,
) -> None:
    """A frame missing any of the four required columns is unrenderable."""
    cols: dict[str, list[object]] = {
        "repo_name": ["anthropic/claude-code", "ollama/ollama"],
        "distinct_pr_openers_90d": [214, 312],
        "gini": [0.54, 0.48],
        "total_prs_opened_90d": [1842, 2104],
    }
    del cols[missing]
    df = pd.DataFrame(cols)

    fig = contributor_concentration_chart(df)

    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "No required columns to render" in annotation_texts


# ---------------------------------------------------------------------------
# _empty_figure private helper
# ---------------------------------------------------------------------------


def test_empty_figure_carries_message_as_annotation() -> None:
    """_empty_figure: trace-less Figure whose annotation is the message, axes hidden."""
    fig = _empty_figure("hi")

    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 0
    annotation_texts = [a.text for a in fig.layout.annotations]
    assert "hi" in annotation_texts
    assert fig.layout.xaxis.visible is False
    assert fig.layout.yaxis.visible is False
