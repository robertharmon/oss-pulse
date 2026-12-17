"""Verifier: contract sections 5.3-5.6 mart column sets match dbt schema.yml.

The data contract lists each mart's columns in a markdown table under
``docs/data_contract.md`` sections 5.3-5.6. The dbt project declares the
same columns in ``dbt/models/marts/schema.yml``. This script compares the
two column name sets per mart and fails if they diverge: a column added
to one surface without the other is a drift bug.

Scope of this first cut:

- Marts only (section 5.3 ``mart_trending_repos``, section 5.4
  ``mart_language_share``, section 5.5 ``mart_contributor_concentration``,
  section 5.6 ``mart_time_of_day_activity``). These sections list columns
  in markdown tables, which are tractable to parse deterministically.
- ``fct_events`` (section 5.1) and ``dim_repos`` / ``dim_actors``
  (section 5.2) describe columns as inline prose rather than tables. A
  prose parser is not in this first cut; those sections rely on
  CODEOWNERS review for drift.
- Column name set only. Column types are not uniformly declared in
  schema.yml today (most columns have no ``data_type``), so a type diff
  would warn on absence rather than disagreement. Column names are the
  biggest drift risk anyway.

Reads:  ``docs/data_contract.md`` and ``dbt/models/marts/schema.yml``.
Fails:  if a mart's column set in the contract differs from schema.yml.

Usage:  ``python -m scripts.check_contract_schema_diff`` from the repo
        root. Exits 0 on pass, 1 on violations with a diagnostic to
        stderr.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

_CONTRACT_PATH_DEFAULT = Path("docs") / "data_contract.md"
_SCHEMA_PATH_DEFAULT = Path("dbt") / "models" / "marts" / "schema.yml"

# Mart section heading: `### 5.N `<mart_name>`` for N in {3,4,5,6}.
# Captures the mart name from the backticks.
_MART_HEADING = re.compile(r"^###\s+5\.[3-6]\s+`([a-z_]+)`", re.MULTILINE)

# A markdown table data row's first column, after the header + separator.
# Rows look like ``| `col_name` | TYPE | notes |``. Captures col_name
# without backticks.
_TABLE_ROW_FIRST_COL = re.compile(r"^\s*\|\s*`([a-z_][a-z0-9_]*)`\s*\|")


def parse_contract_mart_columns(contract_text: str) -> dict[str, list[str]]:
    """Walk sections 5.3-5.6; return ``{mart_name: [col_names]}``.

    Finds each ``### 5.N `mart_name``` heading, then scans forward
    collecting first-column values of the next markdown table (rows
    whose first cell is a backtick-quoted identifier). Table scan ends
    at the first non-matching, non-table line, so trailing prose does
    not accrete columns.
    """
    results: dict[str, list[str]] = {}
    headings = list(_MART_HEADING.finditer(contract_text))
    for i, match in enumerate(headings):
        mart_name = match.group(1)
        start = match.end()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(contract_text)
        section = contract_text[start:end]
        cols: list[str] = []
        in_table = False
        for line in section.splitlines():
            m = _TABLE_ROW_FIRST_COL.match(line)
            if m:
                in_table = True
                cols.append(m.group(1))
            elif in_table and not line.lstrip().startswith("|"):
                break
        results[mart_name] = cols
    return results


def parse_schema_mart_columns(schema_text: str) -> dict[str, list[str]]:
    """Parse the marts schema.yml; return ``{model_name: [col_names]}``.

    Returns every model found. The diff function filters / compares by
    mart name against the contract parser's output.
    """
    doc: Any = yaml.safe_load(schema_text)
    results: dict[str, list[str]] = {}
    for model in doc.get("models", []) or []:
        name = model.get("name")
        if not name:
            continue
        cols = [c["name"] for c in (model.get("columns") or []) if c.get("name")]
        results[name] = cols
    return results


def diff_column_sets(
    contract: dict[str, list[str]],
    schema: dict[str, list[str]],
) -> list[str]:
    """Return violation messages, empty on pass.

    Order-insensitive column comparison; names-only.
    """
    violations: list[str] = []
    contract_marts = set(contract)
    schema_marts = set(schema)

    for mart in sorted(contract_marts - schema_marts):
        violations.append(
            f"mart `{mart}` is declared in the contract but missing from "
            "dbt/models/marts/schema.yml."
        )
    for mart in sorted(schema_marts - contract_marts):
        violations.append(
            f"mart `{mart}` is declared in dbt/models/marts/schema.yml but "
            "missing from the contract (sections 5.3-5.6)."
        )
    for mart in sorted(contract_marts & schema_marts):
        c_cols = set(contract[mart])
        s_cols = set(schema[mart])
        for col in sorted(c_cols - s_cols):
            violations.append(
                f"mart `{mart}`: column `{col}` is in the contract but "
                "missing from schema.yml."
            )
        for col in sorted(s_cols - c_cols):
            violations.append(
                f"mart `{mart}`: column `{col}` is in schema.yml but missing "
                "from the contract."
            )
    return violations


def main() -> int:
    contract_text = _CONTRACT_PATH_DEFAULT.read_text(encoding="utf-8")
    schema_text = _SCHEMA_PATH_DEFAULT.read_text(encoding="utf-8")
    violations = diff_column_sets(
        parse_contract_mart_columns(contract_text),
        parse_schema_mart_columns(schema_text),
    )
    if violations:
        for v in violations:
            print(v, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
