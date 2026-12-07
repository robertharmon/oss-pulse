"""Dashboard data layer.

Reads:  one of the four mart tables from `data_contract.md` §5.
Writes: nothing.

Two implementations:
- `MockDashboardData` reads `dashboard/fixtures/<mart>.csv`. Default
  for local dev and tests; no credentials needed.
- `BigQueryDashboardData` reads from `osp_analytics_<env>.<mart>` via
  `pandas_gbq.read_gbq`. Used at cutover with real data.

`get_data_source()` picks between the two via the
`OSP_DASHBOARD_MODE` environment variable. Default is `mock` so
`streamlit run dashboard/app.py` works without any setup; cutover
flips it to `live`.

Per contract §6.1, snapshot marts (`mart_trending_repos`,
`mart_contributor_concentration`) are partitioned on `as_of_date` and
the dashboard loads the latest partition by LITERAL date (not
`MAX(as_of_date)` — that would scan every partition). The
`as_of_date` argument is how the chart tells the data layer which
partition it wants. Non-snapshot marts (`mart_language_share`,
`mart_time_of_day_activity`) ignore it.

Spec:
- `data_contract.md` §5 (the four marts).
- `data_contract.md` §6.1 (consumer access pattern).
- `cost_model.md` §4.4 (no `CURRENT_DATE()` in recurring queries — a
  Python-computed literal date is the standing rule).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Protocol

import pandas as pd

# pandas_gbq imported module-style so tests patching
# `pandas_gbq.read_gbq` intercept the call. `from pandas_gbq import
# read_gbq` would bypass the patch.
import pandas_gbq  # type: ignore[import-untyped]

# Mart names map 1:1 with contract §5 table names. Kept as a closed
# set so a typo in a chart module blows up here rather than silently
# reading an empty / wrong table.
_SNAPSHOT_MARTS: frozenset[str] = frozenset(
    {"mart_trending_repos", "mart_contributor_concentration"}
)
_NON_SNAPSHOT_MARTS: frozenset[str] = frozenset(
    {"mart_language_share", "mart_time_of_day_activity"}
)
KNOWN_MARTS: frozenset[str] = _SNAPSHOT_MARTS | _NON_SNAPSHOT_MARTS


class DashboardData(Protocol):
    """Protocol every data source implements."""

    def load_mart(
        self,
        mart_name: str,
        *,
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """Load one mart, optionally filtered to a snapshot date.

        - `mart_name` must be in `KNOWN_MARTS`.
        - `as_of_date` is required for snapshot marts and ignored for
          non-snapshot marts. (Enforced by the concrete implementations
          below — the protocol itself only declares the shape.)

        Returns a DataFrame with the columns the contract §5 entry
        promises for that mart.
        """
        ...


# Default fixtures directory, repo-relative. Tests and alternative
# deployments can override via MockDashboardData(fixtures_dir=...).
_DEFAULT_FIXTURES_DIR = Path(__file__).parent.parent.parent / "fixtures"


class MockDashboardData:
    """Reads mart data from CSV fixtures under a directory.

    Default fixtures directory is `dashboard/fixtures/` relative to
    this module; tests inject a different directory when they need
    their own fixtures.
    """

    def __init__(self, fixtures_dir: Path | None = None) -> None:
        self.fixtures_dir = fixtures_dir or _DEFAULT_FIXTURES_DIR

    def load_mart(
        self,
        mart_name: str,
        *,
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """Read `<fixtures_dir>/<mart_name>.csv` and return it as a DataFrame.

        For snapshot marts with `as_of_date` set, additionally filters
        the loaded CSV to rows matching that date — mirroring what the
        live BQ path does with a `WHERE as_of_date = ...` clause.

        Raises:
            ValueError — `mart_name` isn't in `KNOWN_MARTS`.
            FileNotFoundError — fixture CSV is missing.
        """
        if mart_name not in KNOWN_MARTS:
            raise ValueError(
                f"unknown mart {mart_name!r}; known marts: {sorted(KNOWN_MARTS)}"
            )
        path = self.fixtures_dir / f"{mart_name}.csv"
        df = pd.read_csv(path)

        if as_of_date is not None and mart_name in _SNAPSHOT_MARTS:
            # Filter by string compare so we don't care whether the CSV
            # reader parsed `as_of_date` as a date or kept it as a
            # string; both `"2026-12-06"` and `date(2026,12,6).isoformat()`
            # match. Column-preserving slice keeps the schema on empty
            # results.
            df = df[df["as_of_date"].astype(str) == as_of_date.isoformat()]

        return df


class BigQueryDashboardData:
    """Reads mart data from BigQuery via `pandas_gbq.read_gbq`.

    Query shape (from contract §6.1):
    - Snapshot marts: `SELECT * FROM {project}.{dataset}.{mart}
      WHERE as_of_date = DATE('<literal>')`. The literal is computed
      in Python at call time; no `CURRENT_DATE()` in the query itself
      (cost_model §4.4).
    - Non-snapshot marts: `SELECT * FROM {project}.{dataset}.{mart}`.

    Used at cutover; not unit-tested beyond mocking `pandas_gbq.read_gbq`
    to assert the right query is built.
    """

    def __init__(self, project_id: str, dataset_id: str) -> None:
        self.project_id = project_id
        self.dataset_id = dataset_id

    def load_mart(
        self,
        mart_name: str,
        *,
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """Build and run the query for one mart.

        Raises:
            ValueError — `mart_name` isn't in `KNOWN_MARTS`, or a
            snapshot mart was requested without `as_of_date`.
        """
        if mart_name not in KNOWN_MARTS:
            raise ValueError(
                f"unknown mart {mart_name!r}; known marts: {sorted(KNOWN_MARTS)}"
            )

        fq_table = f"`{self.project_id}.{self.dataset_id}.{mart_name}`"
        # S608 suppressions: project_id/dataset_id come from trusted
        # env vars (cutover-set), mart_name is bounded by KNOWN_MARTS,
        # and as_of_date is a `date` object the caller built in Python.
        # No external untrusted input reaches the query — parameterised
        # queries aren't the right tool here because the identifier
        # (table name) can't be parameterised in BigQuery SQL.
        if mart_name in _SNAPSHOT_MARTS:
            if as_of_date is None:
                raise ValueError(
                    f"snapshot mart {mart_name!r} requires an as_of_date; "
                    "pass one computed in Python (cost_model §4.4)"
                )
            query = (
                f"SELECT * FROM {fq_table} "  # noqa: S608
                f"WHERE as_of_date = DATE('{as_of_date.isoformat()}')"
            )
        else:
            query = f"SELECT * FROM {fq_table}"  # noqa: S608

        result: pd.DataFrame = pandas_gbq.read_gbq(query, project_id=self.project_id)
        return result


def get_data_source(
    *,
    env: Mapping[str, str] | None = None,
) -> DashboardData:
    """Return the data source selected by ``OSP_DASHBOARD_MODE``.

    - ``mock`` (default) — `MockDashboardData` with the default
      fixtures dir.
    - ``live`` — `BigQueryDashboardData` with `OSP_DASHBOARD_PROJECT`
      and `OSP_DASHBOARD_DATASET` for the project / dataset.

    Any other value raises `ValueError`.

    `env` is injectable for tests. In production `os.environ` is used.
    """
    env_mapping: Mapping[str, str] = env if env is not None else os.environ
    mode = env_mapping.get("OSP_DASHBOARD_MODE", "mock")

    if mode == "mock":
        return MockDashboardData()
    if mode == "live":
        project = env_mapping.get("OSP_DASHBOARD_PROJECT")
        dataset = env_mapping.get("OSP_DASHBOARD_DATASET")
        if project is None or dataset is None:
            raise ValueError(
                "OSP_DASHBOARD_MODE=live requires OSP_DASHBOARD_PROJECT and "
                "OSP_DASHBOARD_DATASET; one or both were missing from env."
            )
        return BigQueryDashboardData(project_id=project, dataset_id=dataset)
    raise ValueError(f"unknown OSP_DASHBOARD_MODE {mode!r}; expected 'mock' or 'live'")
