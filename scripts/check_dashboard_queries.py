"""Verifier: every dashboard mart query is well-formed against the live
dev BigQuery schema, and none uses ``CURRENT_DATE()``.

Dashboard queries are assembled in
``dashboard/src/osp_dashboard/data.py::BigQueryDashboardData.load_mart``.
At cutover they'll run against prod marts; before that, dry-running them
against dev is a cheap way to catch:

- a column reference broken by a mart schema change,
- an unquoted identifier that doesn't match the real table name,
- a ``CURRENT_DATE()`` creeping back into the query itself (cost model
  §4.4: the snapshot-day literal is computed in Python and baked in, so
  the query cost is stable; a ``CURRENT_DATE()`` in SQL would make the
  cached mart read look like a time-variant query).

``bq query --dry_run`` bills 0 bytes, so this verifier has zero BQ cost.

Reads:  ``dashboard/src/osp_dashboard/data.py`` (imports
        ``BigQueryDashboardData`` + ``KNOWN_MARTS``).
Fails:  if any mart query fails to dry-run against dev, or if any
        assembled query string contains ``CURRENT_DATE``
        (case-insensitive).

Usage:  ``OSP_DEV_PROJECT=<project> OSP_DEV_DATASET=<dataset>
        python -m scripts.check_dashboard_queries`` from the repo root.
        Exits 0 on pass, 1 on violations with a diagnostic to stderr.

        In CI (``ci-dbt.yml``), the job authenticates via WIF; locally,
        the author runs it in Cloud Shell with ADC on.
"""

from __future__ import annotations

import os
import sys
from datetime import date

# Imported at stub time so test patches of
# `scripts.check_dashboard_queries.bigquery.Client` resolve the module
# attribute. Green implementation uses `bigquery.Client` + `QueryJobConfig`.
from google.cloud import bigquery  # noqa: F401


def build_queries(project_id: str, dataset_id: str) -> dict[str, str]:
    """Return ``{mart_name: query_sql}`` using the real dashboard
    assembler. Snapshot marts get a fixed ``as_of_date`` literal."""
    raise NotImplementedError("B11 M6 dashboard query dry-run - query assembler")


def check_no_current_date(queries: dict[str, str]) -> list[str]:
    """Return violation messages for any query containing
    ``CURRENT_DATE`` (case-insensitive)."""
    raise NotImplementedError("B11 M6 dashboard query dry-run - CURRENT_DATE check")


def dry_run_queries(project_id: str, queries: dict[str, str]) -> list[str]:
    """Dry-run each query against BigQuery; return violation messages for
    queries that fail to compile or resolve column / table references."""
    raise NotImplementedError("B11 M6 dashboard query dry-run - dry-run executor")


def main() -> int:
    try:
        project_id = os.environ["OSP_DEV_PROJECT"]
        dataset_id = os.environ["OSP_DEV_DATASET"]
    except KeyError as exc:
        print(
            f"missing required env var {exc.args[0]!r}; see module docstring.",
            file=sys.stderr,
        )
        return 2

    queries = build_queries(project_id, dataset_id)
    violations = check_no_current_date(queries) + dry_run_queries(project_id, queries)
    if violations:
        for v in violations:
            print(v, file=sys.stderr)
        return 1
    return 0


def _default_as_of_date() -> date:
    """Snapshot literal used for dry-run; any valid ``date`` works since
    dry-run doesn't scan rows. Pinned to a date well inside dev's
    retention so a future dev-table expiration change doesn't silently
    change what the verifier covers."""
    return date(2099, 11, 10)


if __name__ == "__main__":
    sys.exit(main())
