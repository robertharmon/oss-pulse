"""Red unit tests for ``osp_dashboard.data``.

Covers the dashboard data layer: the ``MockDashboardData`` CSV source,
the ``BigQueryDashboardData`` live source (with ``pandas_gbq.read_gbq``
patched), and the ``get_data_source`` factory.

Spec:
- ``docs/data_contract.md`` §5 (the four marts and their columns).
- ``docs/data_contract.md`` §6.1 (consumer access pattern: snapshot
  marts load the latest ``as_of_date`` by LITERAL date).
- ``docs/cost_model.md`` §4.4 (no ``CURRENT_DATE()`` in recurring
  queries — Python-computed literal date is the standing rule).

Red-proof: every test fails against the stub either because a stubbed
``__init__`` / method raises ``NotImplementedError`` or because an
assertion against the (not-yet-written) behavior fails. The green
implementation should additionally expose an introspectable
``fixtures_dir`` attribute on ``MockDashboardData`` so test #1 can
verify the default path resolution.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from osp_dashboard.data import (
    BigQueryDashboardData,
    MockDashboardData,
    get_data_source,
)

_REPO_FIXTURES_DIR = (
    Path(__file__).resolve().parent.parent.parent / "dashboard" / "fixtures"
)


# ---------------------------------------------------------------------------
# MockDashboardData — happy paths
# ---------------------------------------------------------------------------


def test_mock_default_fixtures_dir_resolves_to_dashboard_fixtures() -> None:
    """Default ``MockDashboardData()`` points at ``dashboard/fixtures/``.

    Docstring on ``MockDashboardData``: "Default fixtures directory is
    ``dashboard/fixtures/`` relative to this module."
    """
    source = MockDashboardData()

    # Green implementation must expose ``fixtures_dir`` as an attribute.
    # ``getattr`` (not ``source.fixtures_dir``) sidesteps the stub↔green mypy
    # deadlock: the stub has no such attr, the green impl does, so a plain
    # access needs an ignore in one state and errors in the other. ``getattr``
    # returns ``Any`` and typechecks against both.
    fixtures_dir = getattr(source, "fixtures_dir")  # noqa: B009
    assert Path(fixtures_dir).resolve() == _REPO_FIXTURES_DIR.resolve()


def test_mock_load_trending_without_as_of_date_returns_full_fixture() -> None:
    """``mart_trending_repos`` fixture has 15 rows; no date filter → all 15."""
    source = MockDashboardData()

    df = source.load_mart("mart_trending_repos")

    assert isinstance(df, pd.DataFrame)
    # Fixture has 15 rows (see dashboard/fixtures/mart_trending_repos.csv).
    assert len(df) == 15
    # Columns promised by data_contract.md §5.3.
    assert "repo_name" in df.columns
    assert "stars_delta_wow" in df.columns


def test_mock_load_trending_with_matching_as_of_date_returns_all_rows() -> None:
    """All 15 fixture rows carry ``as_of_date=2026-12-06``, so filtering to
    that date keeps every row."""
    source = MockDashboardData()

    df = source.load_mart("mart_trending_repos", as_of_date=date(2026, 12, 6))

    assert len(df) == 15


def test_mock_load_trending_with_nonmatching_as_of_date_returns_empty() -> None:
    """No fixture row has ``as_of_date=2026-01-01`` → empty frame, same columns."""
    source = MockDashboardData()

    df = source.load_mart("mart_trending_repos", as_of_date=date(2026, 1, 1))

    assert len(df) == 0
    # Columns still present — the filter yields an empty slice, not a bare frame.
    assert "repo_name" in df.columns
    assert "stars_delta_wow" in df.columns


# ---------------------------------------------------------------------------
# MockDashboardData — error paths
# ---------------------------------------------------------------------------


def test_mock_unknown_mart_raises_valueerror() -> None:
    """Unknown mart name is a caller bug; docstring promises ``ValueError``."""
    source = MockDashboardData()

    with pytest.raises(ValueError):
        source.load_mart("mart_nonexistent")


def test_mock_missing_fixture_file_raises_filenotfounderror() -> None:
    """Fixtures dir that doesn't contain the mart CSV → ``FileNotFoundError``."""
    source = MockDashboardData(fixtures_dir=Path("/does/not/exist"))

    with pytest.raises(FileNotFoundError):
        source.load_mart("mart_trending_repos")


def test_mock_injected_fixtures_dir_is_honored(tmp_path: Path) -> None:
    """A fixtures_dir passed to the constructor is used in preference to the default."""
    csv_path = tmp_path / "mart_language_share.csv"
    csv_path.write_text(
        "language,share_pct\npython,42.0\nrust,13.5\n",
        encoding="utf-8",
    )
    source = MockDashboardData(fixtures_dir=tmp_path)

    df = source.load_mart("mart_language_share")

    assert len(df) == 2
    assert set(df["language"]) == {"python", "rust"}


# ---------------------------------------------------------------------------
# BigQueryDashboardData — happy paths (pandas_gbq.read_gbq patched)
# ---------------------------------------------------------------------------


def test_bq_snapshot_mart_with_as_of_date_builds_literal_date_query() -> None:
    """Snapshot mart + ``as_of_date`` → ``WHERE as_of_date = DATE('2026-12-06')``.

    The literal must appear verbatim (cost_model §4.4 bans
    ``CURRENT_DATE()`` in recurring queries). The fully-qualified table
    name must appear in the query. ``read_gbq``'s return value is
    returned verbatim.
    """
    returned = pd.DataFrame({"repo_name": ["foo/bar"], "stars_delta_wow": [10]})
    with patch("pandas_gbq.read_gbq", return_value=returned) as m:
        source = BigQueryDashboardData("oss-pulse-2026", "osp_analytics_prod")

        got = source.load_mart("mart_trending_repos", as_of_date=date(2026, 12, 6))

    assert m.call_count == 1
    query = cast(str, m.call_args[0][0])
    assert "`oss-pulse-2026.osp_analytics_prod.mart_trending_repos`" in query
    assert "WHERE as_of_date = DATE('2026-12-06')" in query
    assert "CURRENT_DATE" not in query
    # read_gbq's DataFrame is returned verbatim — no post-filtering.
    pd.testing.assert_frame_equal(got, returned)


def test_bq_non_snapshot_mart_without_date_builds_plain_select() -> None:
    """Non-snapshot mart → ``SELECT *`` with NO ``WHERE`` clause."""
    returned = pd.DataFrame({"language": ["python"], "share_pct": [42.0]})
    with patch("pandas_gbq.read_gbq", return_value=returned) as m:
        source = BigQueryDashboardData("oss-pulse-2026", "osp_analytics_prod")

        source.load_mart("mart_language_share")

    query = cast(str, m.call_args[0][0])
    assert "`oss-pulse-2026.osp_analytics_prod.mart_language_share`" in query
    assert "WHERE" not in query.upper()


def test_bq_non_snapshot_mart_with_as_of_date_still_ignored() -> None:
    """Non-snapshot mart with ``as_of_date`` set → date is silently ignored
    (Protocol contract: "non-snapshot marts ignore it")."""
    returned = pd.DataFrame({"language": ["python"], "share_pct": [42.0]})
    with patch("pandas_gbq.read_gbq", return_value=returned) as m:
        source = BigQueryDashboardData("oss-pulse-2026", "osp_analytics_prod")

        source.load_mart("mart_language_share", as_of_date=date(2026, 12, 6))

    query = cast(str, m.call_args[0][0])
    assert "WHERE" not in query.upper()
    assert "2026-12-06" not in query


# ---------------------------------------------------------------------------
# BigQueryDashboardData — error paths
# ---------------------------------------------------------------------------


def test_bq_unknown_mart_raises_valueerror() -> None:
    """Unknown mart name is a caller bug; docstring promises ``ValueError``."""
    with patch("pandas_gbq.read_gbq") as m:
        source = BigQueryDashboardData("oss-pulse-2026", "osp_analytics_prod")

        with pytest.raises(ValueError):
            source.load_mart("mart_nonexistent")

    # Query never gets run — the validation fires before read_gbq.
    assert m.call_count == 0


def test_bq_snapshot_mart_without_as_of_date_raises_valueerror() -> None:
    """Snapshot marts load the latest partition by LITERAL date (contract §6.1);
    calling without ``as_of_date`` can't build a safe query → ``ValueError``."""
    with patch("pandas_gbq.read_gbq") as m:
        source = BigQueryDashboardData("oss-pulse-2026", "osp_analytics_prod")

        with pytest.raises(ValueError):
            source.load_mart("mart_trending_repos")

    assert m.call_count == 0


# ---------------------------------------------------------------------------
# get_data_source — factory
# ---------------------------------------------------------------------------


def test_factory_default_env_returns_mock() -> None:
    """Empty env → default mode is ``mock``."""
    got = get_data_source(env=cast(Any, {}))

    assert isinstance(got, MockDashboardData)


def test_factory_explicit_mock_mode_returns_mock() -> None:
    """``OSP_DASHBOARD_MODE=mock`` → ``MockDashboardData``."""
    got = get_data_source(env=cast(Any, {"OSP_DASHBOARD_MODE": "mock"}))

    assert isinstance(got, MockDashboardData)


def test_factory_live_mode_returns_bigquery_with_project_and_dataset() -> None:
    """``OSP_DASHBOARD_MODE=live`` with required env → ``BigQueryDashboardData``
    initialized with the env's project / dataset."""
    got = get_data_source(
        env=cast(
            Any,
            {
                "OSP_DASHBOARD_MODE": "live",
                "OSP_DASHBOARD_PROJECT": "oss-pulse-2026",
                "OSP_DASHBOARD_DATASET": "osp_analytics_prod",
            },
        )
    )

    assert isinstance(got, BigQueryDashboardData)
    # Green impl must expose project_id / dataset_id as attributes.
    # ``getattr`` (not ``got.project_id``) sidesteps the stub↔green mypy
    # deadlock — see test_mock_default_fixtures_dir_resolves_to_dashboard_fixtures.
    assert getattr(got, "project_id") == "oss-pulse-2026"  # noqa: B009
    assert getattr(got, "dataset_id") == "osp_analytics_prod"  # noqa: B009


def test_factory_live_mode_missing_project_env_raises() -> None:
    """``live`` mode without ``OSP_DASHBOARD_PROJECT`` → ``ValueError``.

    (Locked here; the green impl may raise ``KeyError`` but then this
    test is the forcing function to pick one. We lock on ``ValueError``
    to match the caller-bug family used elsewhere in this module.)
    """
    with pytest.raises(ValueError):
        get_data_source(
            env=cast(
                Any,
                {
                    "OSP_DASHBOARD_MODE": "live",
                    "OSP_DASHBOARD_DATASET": "osp_analytics_prod",
                },
            )
        )


def test_factory_unknown_mode_raises_valueerror() -> None:
    """Any ``OSP_DASHBOARD_MODE`` value that isn't ``mock``/``live``
    is a config bug → ``ValueError`` (docstring)."""
    with pytest.raises(ValueError):
        get_data_source(env=cast(Any, {"OSP_DASHBOARD_MODE": "weird"}))


# Suppress "imported but unused" if MagicMock ends up unused across refactors;
# kept to document intent that read_gbq is mocked at the module boundary.
_ = MagicMock
