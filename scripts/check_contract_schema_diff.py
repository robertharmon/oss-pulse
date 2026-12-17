"""Verifier: contract §5.3-§5.6 mart column sets match dbt schema.yml.

The data contract lists each mart's columns in a markdown table under
``docs/data_contract.md`` §5.3-§5.6. The dbt project declares the same
columns in ``dbt/models/marts/schema.yml``. This script compares the two
column name sets per mart and fails if they diverge: a column added to
one surface without the other is a drift bug.

Scope of this first cut:

- Marts only (§5.3 `mart_trending_repos`, §5.4 `mart_language_share`,
  §5.5 `mart_contributor_concentration`, §5.6 `mart_time_of_day_activity`).
  These sections list columns in markdown tables, which are tractable to
  parse deterministically.
- `fct_events` (§5.1) and `dim_repos` / `dim_actors` (§5.2) describe
  columns as inline prose ("`event_id` (PK), `event_type`, …") rather
  than tables. A prose parser is not in this first cut; those sections
  rely on CODEOWNERS review for drift.
- Column name set only. Column types are not uniformly declared in
  schema.yml today (most columns have no `data_type`), so a type diff
  would warn on absence rather than disagreement. Column names are the
  biggest drift risk anyway - a missing column is caught; a wrong type
  on an existing column still needs human review until schema.yml grows
  `data_type` project-wide.

Reads:  ``docs/data_contract.md`` and ``dbt/models/marts/schema.yml``.
Fails:  if a mart's column set in the contract differs from schema.yml.

Usage:  ``python -m scripts.check_contract_schema_diff`` from the repo
        root. Exits 0 on pass, 1 on violations with a diagnostic to
        stderr.
"""

from __future__ import annotations

import sys


def parse_contract_mart_columns(contract_text: str) -> dict[str, list[str]]:
    """Parse §5.3-§5.6 markdown tables; return {mart_name: [col_names]}."""
    raise NotImplementedError("B11 M4 contract-schema diff - contract parser")


def parse_schema_mart_columns(schema_text: str) -> dict[str, list[str]]:
    """Parse the marts schema.yml; return {mart_name: [col_names]}."""
    raise NotImplementedError("B11 M4 contract-schema diff - schema parser")


def diff_column_sets(
    contract: dict[str, list[str]],
    schema: dict[str, list[str]],
) -> list[str]:
    """Return a list of violation messages, empty on pass."""
    raise NotImplementedError("B11 M4 contract-schema diff - set diff")


def main() -> int:
    raise NotImplementedError("B11 M4 contract-schema diff - main")


if __name__ == "__main__":
    sys.exit(main())
