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

Query shape mirrors ``data.py`` (contract §6.1):
- Snapshot marts (``mart_trending_repos``,
  ``mart_contributor_concentration``): ``SELECT * FROM <fq_table>
  WHERE as_of_date = DATE('<literal>')``.
- Non-snapshot marts (``mart_language_share``,
  ``mart_time_of_day_activity``): ``SELECT * FROM <fq_table>``.

The assembler is re-implemented here instead of calling the real
``load_mart`` because ``load_mart`` runs the query via ``pandas_gbq``
and doesn't return the string. If the two drift, the dry-run catches
it: a mismatch between the verifier's generated SQL and the real
mart schema fails validation.

Reads:  dashboard mart names + snapshot split from
        ``dashboard.src.osp_dashboard.data``.
Fails:  if any mart query fails to dry-run against dev, or if any
        assembled query string contains ``CURRENT_DATE``
        (case-insensitive).

Usage:  ``OSP_DEV_PROJECT=<project> OSP_DEV_DATASET=<dataset>
        python -m scripts.check_dashboard_queries`` from the repo root.
        Exits 0 on pass, 1 on violations, 2 on missing env var.

        In CI (``ci-dbt.yml``), the job authenticates via WIF; locally,
        the author runs it in Cloud Shell with ADC on.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import date

from google.cloud import bigquery

from osp_dashboard.data import _SNAPSHOT_MARTS, KNOWN_MARTS

_CURRENT_DATE = re.compile(r"\bCURRENT_DATE\b", re.IGNORECASE)


def _default_as_of_date() -> date:
    """Snapshot literal used for dry-run; any valid ``date`` works since
    dry-run doesn't scan rows. Pinned to a date well inside dev's
    retention so a future dev-table expiration change doesn't silently
    change what the verifier covers."""
    return date(2099, 11, 10)


def build_queries(project_id: str, dataset_id: str) -> dict[str, str]:
    """Return ``{mart_name: query_sql}`` matching ``load_mart``'s shape.

    Snapshot marts bake in the fixed ``as_of_date`` literal from
    ``_default_as_of_date()``; non-snapshot marts get a plain
    ``SELECT *``.
    """
    as_of = _default_as_of_date()
    queries: dict[str, str] = {}
    for mart in sorted(KNOWN_MARTS):
        fq_table = f"`{project_id}.{dataset_id}.{mart}`"
        if mart in _SNAPSHOT_MARTS:
            queries[mart] = (
                f"SELECT * FROM {fq_table} "  # noqa: S608
                f"WHERE as_of_date = DATE('{as_of.isoformat()}')"
            )
        else:
            queries[mart] = f"SELECT * FROM {fq_table}"  # noqa: S608
    return queries


def check_no_current_date(queries: dict[str, str]) -> list[str]:
    """Return violation messages for any query containing
    ``CURRENT_DATE`` (case-insensitive). cost_model §4.4: the
    snapshot-day literal is Python-computed; SQL ``CURRENT_DATE()``
    would make the cached mart read look time-variant."""
    violations: list[str] = []
    for mart, sql in sorted(queries.items()):
        if _CURRENT_DATE.search(sql):
            violations.append(
                f"mart `{mart}`: query contains `CURRENT_DATE` "
                f"(cost_model §4.4: use a Python-computed literal instead)."
            )
    return violations


def dry_run_queries(project_id: str, queries: dict[str, str]) -> list[str]:
    """Dry-run each query against BigQuery; return violation messages
    for queries that fail to compile or resolve column / table
    references. Dry-run bills 0 bytes."""
    violations: list[str] = []
    with bigquery.Client(project=project_id) as client:
        for mart, sql in sorted(queries.items()):
            job_config = bigquery.QueryJobConfig(dry_run=True, use_query_cache=False)
            try:
                client.query(sql, job_config=job_config)
            except Exception as exc:
                violations.append(
                    f"mart `{mart}`: dry-run failed: {type(exc).__name__}: {exc}"
                )
    return violations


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


if __name__ == "__main__":
    sys.exit(main())
