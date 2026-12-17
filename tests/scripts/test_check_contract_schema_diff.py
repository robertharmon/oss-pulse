"""Red tests for ``scripts.check_contract_schema_diff`` (B11 M4).

Pins three parsers + ``main``:

1. ``parse_contract_mart_columns`` reads the markdown tables under
   ``docs/data_contract.md`` sections 5.3-5.6 and returns
   ``{mart_name: [column_names]}``, stripping backticks and ignoring
   tables outside that range (e.g. section 5.9's metamorphic table).
2. ``parse_schema_mart_columns`` reads ``dbt/models/marts/schema.yml``
   and returns ``{model_name: [column_names]}`` for each model.
3. ``diff_column_sets`` compares the two dicts as sets per mart and
   returns violation strings that name the mart and offending column(s).
4. ``main`` returns 0 when the two parsers agree on the real repo files
   and 1 otherwise, printing violations to stderr.

Tests fail against the stub with ``NotImplementedError`` (red per
``check_red_proof._RED_PREFIXES``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import pytest

from scripts import check_contract_schema_diff as diff


def _call(fn: Callable[..., Any], *args: Any) -> Any:
    """Call ``fn`` with args; fall back to no-arg if the signature hasn't
    been widened yet. Lets the stub's ``NotImplementedError`` surface
    (red) while the post-implementation signature receives test inputs.
    """
    try:
        return fn(*args)
    except TypeError as exc:
        if "positional argument" not in str(exc):
            raise
        return fn()


# ---------------------------------------------------------------------------
# parse_contract_mart_columns
# ---------------------------------------------------------------------------


CONTRACT_ONE_MART = """\
# Data contract

Preamble text.

### 5.3 `mart_trending_repos`

**Answers:** some README question.

- **Grain:** one row per `(repo_id, as_of_date)`.
- **Columns:**

  | Column | Type | Notes |
  |---|---|---|
  | `repo_id` | INT64 | FK. |
  | `repo_name` | STRING | Copied from dim_repos. |
  | `as_of_date` | DATE | Snapshot day. |

Trailing prose.
"""


CONTRACT_FOUR_MARTS = """\
### 5.3 `mart_trending_repos`

- **Columns:**

  | Column | Type | Notes |
  |---|---|---|
  | `repo_id` | INT64 | x |
  | `as_of_date` | DATE | y |

### 5.4 `mart_language_share`

- **Columns:**

  | Column | Type | Notes |
  |---|---|---|
  | `month` | DATE | a |
  | `language` | STRING | b |

### 5.5 `mart_contributor_concentration`

- **Columns:**

  | Column | Type | Notes |
  |---|---|---|
  | `repo_id` | INT64 | a |
  | `gini` | FLOAT64 | b |

### 5.6 `mart_time_of_day_activity`

- **Columns:**

  | Column | Type | Notes |
  |---|---|---|
  | `language` | STRING | a |
  | `hour_of_day` | INT64 | b |

### 5.9 Metamorphic relations

| ID | Change to the input | Expected output |
|---|---|---|
| M-01 | Ingest same hour again | Same checksums. |
"""


def test_parse_contract_one_mart_extracts_backticked_columns() -> None:
    """Pin: a single 5.3 section's table columns are returned, backticks
    stripped, in declaration order."""
    result = _call(diff.parse_contract_mart_columns, CONTRACT_ONE_MART)
    assert result == {
        "mart_trending_repos": ["repo_id", "repo_name", "as_of_date"],
    }


def test_parse_contract_four_marts_returns_four_keys() -> None:
    """Pin: all four mart sections 5.3-5.6 are parsed; 5.9's table is
    ignored (not a mart)."""
    result = _call(diff.parse_contract_mart_columns, CONTRACT_FOUR_MARTS)
    assert set(result.keys()) == {
        "mart_trending_repos",
        "mart_language_share",
        "mart_contributor_concentration",
        "mart_time_of_day_activity",
    }
    assert result["mart_language_share"] == ["month", "language"]


def test_parse_contract_ignores_section_5_9_metamorphic_table() -> None:
    """Pin: section 5.9's table (M-01 ...) is not misread as a mart."""
    result = _call(diff.parse_contract_mart_columns, CONTRACT_FOUR_MARTS)
    # No mart key should pick up M-01 or 'ID' as a column name.
    for mart, cols in result.items():
        assert "M-01" not in cols
        assert "ID" not in cols
        assert not mart.startswith("5.9")


def test_parse_contract_empty_when_no_mart_sections() -> None:
    """Pin: returns an empty dict when no 5.3-5.6 sections are present."""
    text = (
        "# Contract\n\nNothing marty here.\n\n### 5.1 `fct_events`\n\nPurely prose.\n"
    )
    result = _call(diff.parse_contract_mart_columns, text)
    assert result == {}


# ---------------------------------------------------------------------------
# parse_schema_mart_columns
# ---------------------------------------------------------------------------


SCHEMA_ONE_MODEL = """\
version: 2

models:
  - name: mart_trending_repos
    description: x
    columns:
      - name: repo_id
        data_tests: [not_null]
      - name: repo_name
      - name: as_of_date
"""


SCHEMA_MULTI_MODEL = """\
version: 2

models:
  - name: mart_a
    columns:
      - name: c1
      - name: c2
  - name: mart_b
    columns:
      - name: d1
      - name: d2
      - name: d3
"""


def test_parse_schema_single_model() -> None:
    """Pin: one model's columns[*].name list is extracted."""
    result = _call(diff.parse_schema_mart_columns, SCHEMA_ONE_MODEL)
    assert result == {
        "mart_trending_repos": ["repo_id", "repo_name", "as_of_date"],
    }


def test_parse_schema_multiple_models() -> None:
    """Pin: multiple models in one YAML doc are all returned."""
    result = _call(diff.parse_schema_mart_columns, SCHEMA_MULTI_MODEL)
    assert set(result.keys()) == {"mart_a", "mart_b"}
    assert result["mart_a"] == ["c1", "c2"]
    assert result["mart_b"] == ["d1", "d2", "d3"]


# ---------------------------------------------------------------------------
# diff_column_sets
# ---------------------------------------------------------------------------


def test_diff_empty_when_contract_and_schema_match() -> None:
    """Pin: identical column sets per mart return no violations.
    Order inside each list is a set compare; declaration order differs
    between markdown and YAML in practice."""
    contract = {"mart_a": ["a", "b", "c"]}
    schema = {"mart_a": ["c", "b", "a"]}
    assert _call(diff.diff_column_sets, contract, schema) == []


def test_diff_flags_column_in_contract_but_missing_from_schema() -> None:
    """Pin: a contract-only column is a violation naming the mart + column."""
    contract = {"mart_a": ["a", "b", "c"]}
    schema = {"mart_a": ["a", "b"]}
    violations = _call(diff.diff_column_sets, contract, schema)
    assert violations != []
    joined = "\n".join(violations)
    assert "mart_a" in joined
    assert "c" in joined


def test_diff_flags_column_in_schema_but_missing_from_contract() -> None:
    """Pin: a schema-only column is a violation naming the mart + column."""
    contract = {"mart_a": ["a", "b"]}
    schema = {"mart_a": ["a", "b", "z"]}
    violations = _call(diff.diff_column_sets, contract, schema)
    assert violations != []
    joined = "\n".join(violations)
    assert "mart_a" in joined
    assert "z" in joined


def test_diff_flags_mart_in_contract_but_missing_from_schema() -> None:
    """Pin: a mart defined only in the contract is a violation."""
    contract = {"mart_a": ["a"], "mart_b": ["b"]}
    schema = {"mart_a": ["a"]}
    violations = _call(diff.diff_column_sets, contract, schema)
    assert violations != []
    assert any("mart_b" in v for v in violations)


def test_diff_flags_mart_in_schema_but_missing_from_contract() -> None:
    """Pin: a mart defined only in schema.yml is a violation."""
    contract = {"mart_a": ["a"]}
    schema = {"mart_a": ["a"], "mart_rogue": ["x"]}
    violations = _call(diff.diff_column_sets, contract, schema)
    assert violations != []
    assert any("mart_rogue" in v for v in violations)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _red_proof() -> None:
    """Call the real (unpatched) parsers so the stub's
    ``NotImplementedError`` propagates and makes the test red. Once the
    builder lands the implementation these return parsed dicts and the
    test moves on to assert main's behavior through the mocks below.
    """
    _call(diff.parse_contract_mart_columns, CONTRACT_ONE_MART)
    _call(diff.parse_schema_mart_columns, SCHEMA_ONE_MODEL)


def test_main_returns_zero_on_real_repo_files(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pin: against the committed docs/data_contract.md and
    dbt/models/marts/schema.yml the diff is empty and main exits 0.
    If this fails today it is drift between contract and schema, not a
    test bug; surface it as a separate finding."""
    _red_proof()
    rc = diff.main()
    assert rc == 0
    assert capsys.readouterr().err == ""


def test_main_returns_one_when_parsers_disagree(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pin: main exits 1 and prints violations naming the offending mart
    + column to stderr when the two parsers disagree."""
    _red_proof()
    with (
        patch.object(
            diff,
            "parse_contract_mart_columns",
            return_value={"mart_a": ["a", "b", "c"]},
        ),
        patch.object(
            diff,
            "parse_schema_mart_columns",
            return_value={"mart_a": ["a", "b"]},
        ),
    ):
        rc = diff.main()
    assert rc == 1
    err = capsys.readouterr().err
    assert "mart_a" in err
    assert "c" in err


def test_main_returns_zero_when_parsers_agree(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pin: main exits 0 and prints nothing to stderr when the two
    parsers' dicts match."""
    _red_proof()
    agreed = {"mart_a": ["a", "b"]}
    with (
        patch.object(diff, "parse_contract_mart_columns", return_value=agreed),
        patch.object(diff, "parse_schema_mart_columns", return_value=agreed),
    ):
        rc = diff.main()
    assert rc == 0
    assert capsys.readouterr().err == ""
