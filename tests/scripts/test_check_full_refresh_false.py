"""Red tests for ``scripts.check_full_refresh_false`` (B11 M4).

Pins the two invariants of the scanner:

1. ``dbt_project.yml`` must contain ``+full_refresh: false`` under
   ``models.oss_pulse:``.
2. No SQL file under ``dbt/models/`` may reinstate
   ``full_refresh=True`` (case-insensitive) in a ``{{ config(...) }}``.

Tests pass controlled file trees via ``tmp_path`` and point the check
functions at them. The stub currently takes no args; these tests
assume the signatures::

    check_project_default(project_yml_path: Path) -> list[str]
    check_model_files(models_dir: Path) -> list[str]

Each test fails on the stub with ``NotImplementedError`` (red per
``check_red_proof._RED_PREFIXES``).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from scripts import check_full_refresh_false as scanner


def _call(fn: Callable[..., list[str]], *args: Any) -> list[str]:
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
# check_project_default
# ---------------------------------------------------------------------------


PROJECT_YML_OK = """\
name: oss_pulse
version: '1.0'
profile: oss_pulse

models:
  oss_pulse:
    +full_refresh: false
    +materialized: view
"""

PROJECT_YML_MISSING = """\
name: oss_pulse
version: '1.0'
profile: oss_pulse

models:
  oss_pulse:
    +materialized: view
"""

PROJECT_YML_TRUE = """\
name: oss_pulse
version: '1.0'
profile: oss_pulse

models:
  oss_pulse:
    +full_refresh: True
    +materialized: view
"""


def _write_project_yml(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "dbt_project.yml"
    path.write_text(text)
    return path


def test_project_default_pass_when_full_refresh_false_present(tmp_path: Path) -> None:
    """Pin invariant 1: project-level ``+full_refresh: false`` is accepted."""
    yml = _write_project_yml(tmp_path, PROJECT_YML_OK)
    assert _call(scanner.check_project_default, yml) == []


def test_project_default_violation_when_line_missing(tmp_path: Path) -> None:
    """Pin invariant 1: missing project-level default is a violation."""
    yml = _write_project_yml(tmp_path, PROJECT_YML_MISSING)
    violations = _call(scanner.check_project_default, yml)
    assert violations != []


def test_project_default_violation_when_set_true(tmp_path: Path) -> None:
    """Pin invariant 1: ``+full_refresh: True`` (any case) is a violation."""
    yml = _write_project_yml(tmp_path, PROJECT_YML_TRUE)
    violations = _call(scanner.check_project_default, yml)
    assert violations != []


# ---------------------------------------------------------------------------
# check_model_files
# ---------------------------------------------------------------------------


def _make_models_dir(tmp_path: Path) -> Path:
    models = tmp_path / "dbt" / "models"
    models.mkdir(parents=True)
    return models


def test_model_files_pass_when_no_sql_sets_full_refresh_true(
    tmp_path: Path,
) -> None:
    """Pin invariant 2: SQL without a ``full_refresh=True`` is accepted."""
    models = _make_models_dir(tmp_path)
    (models / "fct_events.sql").write_text(
        "{{ config(materialized='incremental') }}\nselect 1 as x\n"
    )
    (models / "dim_repo.sql").write_text("select 1 as x\n")
    assert _call(scanner.check_model_files, models) == []


def test_model_files_violation_includes_offending_path(tmp_path: Path) -> None:
    """Pin invariant 2: ``full_refresh=True`` in a config block is a violation,
    and the message names the file so the operator can find it."""
    models = _make_models_dir(tmp_path)
    bad = models / "fct_events.sql"
    bad.write_text(
        "{{ config(materialized='incremental', full_refresh=True) }}\nselect 1 as x\n"
    )
    violations = _call(scanner.check_model_files, models)
    assert violations != []
    assert any("fct_events" in v for v in violations)


@pytest.mark.parametrize(
    "snippet",
    [
        "full_refresh=True",
        "full_refresh=TRUE",
        "full_refresh = True",
        "full_refresh='true'",
        'full_refresh="True"',
    ],
)
def test_model_files_case_and_quote_variations_all_caught(
    tmp_path: Path, snippet: str
) -> None:
    """Pin invariant 2: mechanical shape check catches case/quote variants."""
    models = _make_models_dir(tmp_path)
    (models / "m.sql").write_text(
        f"{{{{ config(materialized='incremental', {snippet}) }}}}\nselect 1\n"
    )
    violations = _call(scanner.check_model_files, models)
    assert violations != [], f"variant not caught: {snippet!r}"


def test_model_files_pass_when_full_refresh_false_or_absent(tmp_path: Path) -> None:
    """Pin invariant 2: ``full_refresh=False`` and absence are both accepted."""
    models = _make_models_dir(tmp_path)
    (models / "a.sql").write_text(
        "{{ config(materialized='incremental', full_refresh=False) }}\nselect 1\n"
    )
    (models / "b.sql").write_text("select 1\n")
    assert _call(scanner.check_model_files, models) == []


def test_model_files_ignores_sql_outside_models_dir(tmp_path: Path) -> None:
    """Pin invariant 2: singular tests under ``dbt/tests/`` are not models and
    must not be scanned (they can't take a materialization config)."""
    models = _make_models_dir(tmp_path)
    (models / "ok.sql").write_text("select 1\n")
    # sibling dir — tests, snapshots, macros etc. are outside models/
    other = tmp_path / "dbt" / "tests"
    other.mkdir()
    (other / "assert_x.sql").write_text(
        "-- {{ config(full_refresh=True) }}\nselect 1 where 1=0\n"
    )
    assert _call(scanner.check_model_files, models) == []


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _red_proof(tmp_path: Path) -> None:
    """Call the real (unpatched) check functions so the stub's
    ``NotImplementedError`` propagates and makes the test red. After
    the builder lands the implementation, these calls return ``[]``
    cleanly against the controlled tmp_path tree and the test moves on
    to assert main's behavior through the mocks below.
    """
    yml = tmp_path / "dbt_project.yml"
    yml.write_text(PROJECT_YML_OK)
    models = tmp_path / "models"
    models.mkdir()
    (models / "ok.sql").write_text("select 1\n")
    assert _call(scanner.check_project_default, yml) == []
    assert _call(scanner.check_model_files, models) == []


def test_main_returns_zero_when_both_checks_clean(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pin main: 0 exit when both checks return empty lists."""
    _red_proof(tmp_path)
    with (
        patch.object(scanner, "check_project_default", return_value=[]),
        patch.object(scanner, "check_model_files", return_value=[]),
    ):
        rc = scanner.main()
    assert rc == 0
    assert capsys.readouterr().err == ""


def test_main_returns_one_and_prints_violations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pin main: 1 exit and violations printed to stderr when either fails."""
    _red_proof(tmp_path)
    with (
        patch.object(scanner, "check_project_default", return_value=["proj violation"]),
        patch.object(scanner, "check_model_files", return_value=["model violation"]),
    ):
        rc = scanner.main()
    assert rc == 1
    err = capsys.readouterr().err
    assert "proj violation" in err
    assert "model violation" in err


def test_main_returns_one_when_only_model_check_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Pin main: 1 exit when only one of the two checks has violations."""
    _red_proof(tmp_path)
    with (
        patch.object(scanner, "check_project_default", return_value=[]),
        patch.object(scanner, "check_model_files", return_value=["x"]),
    ):
        rc = scanner.main()
    assert rc == 1
    assert "x" in capsys.readouterr().err
