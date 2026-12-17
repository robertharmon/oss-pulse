"""Verifier: every dbt incremental model has ``full_refresh: false``.

Cost model §7: a scheduled full refresh on ``fct_events`` would scan 400
days of raw and burn the daily BQ budget on data that's already correct
in the incremental partitions. Project-wide ``+full_refresh: false``
lives in ``dbt_project.yml`` and covers every model by default.

This script enforces two invariants:

1. ``dbt_project.yml`` has ``+full_refresh: false`` at the
   ``models.oss_pulse`` scope (the project-level default).
2. No model SQL file reinstates ``full_refresh=True`` in its own
   ``{{ config(...) }}`` block (case-insensitive scan).

Reads:  ``dbt/dbt_project.yml`` and every ``dbt/models/**/*.sql``.
Fails:  if the project-level default is missing, or any model SQL
        contains ``full_refresh=True`` / ``full_refresh = True``
        (case-insensitive, quoted or not).

Usage:  ``python -m scripts.check_full_refresh_false`` from the repo
        root. Exits 0 on pass, 1 on violations with a diagnostic to
        stderr.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# A line like `    +full_refresh: false` under `models.oss_pulse`. Captures
# the value verbatim so the violation message can quote it.
_PROJECT_DEFAULT_LINE = re.compile(r"^\s*\+full_refresh:\s*(\S+)\s*$", re.MULTILINE)

# `full_refresh=True`, `full_refresh = True`, `full_refresh='true'`,
# `full_refresh="TRUE"` — all case-insensitive. Mechanical shape check,
# doesn't parse Jinja.
_MODEL_FULL_REFRESH_TRUE = re.compile(
    r"full_refresh\s*=\s*['\"]?true['\"]?", re.IGNORECASE
)

_PROJECT_YML_DEFAULT = Path("dbt") / "dbt_project.yml"
_MODELS_DIR_DEFAULT = Path("dbt") / "models"


def check_project_default(project_yml_path: Path) -> list[str]:
    """Verify ``dbt_project.yml`` has ``+full_refresh: false`` at the
    project-level default (under ``models.oss_pulse:``). Returns a list of
    violation messages; empty on pass.
    """
    text = project_yml_path.read_text(encoding="utf-8")
    match = _PROJECT_DEFAULT_LINE.search(text)
    if match is None:
        return [
            f"{project_yml_path}: project-level `+full_refresh: false` "
            "not found under `models.oss_pulse:` (cost_model §7)."
        ]
    value = match.group(1)
    if value != "false":
        return [
            f"{project_yml_path}: project-level `+full_refresh` is "
            f"{value!r}; expected literal `false` (cost_model §7)."
        ]
    return []


def check_model_files(models_dir: Path) -> list[str]:
    """Scan every ``*.sql`` file under ``models_dir`` for a config block
    that reinstates ``full_refresh=True``. Returns a list of violation
    messages (one per offending file); empty on pass.
    """
    violations: list[str] = []
    for sql_path in sorted(models_dir.rglob("*.sql")):
        text = sql_path.read_text(encoding="utf-8")
        if _MODEL_FULL_REFRESH_TRUE.search(text):
            violations.append(
                f"{sql_path}: contains `full_refresh=True` in a config "
                "block; a scheduled full refresh would scan the whole "
                "retention window (cost_model §7)."
            )
    return violations


def main() -> int:
    violations = check_project_default(_PROJECT_YML_DEFAULT) + check_model_files(
        _MODELS_DIR_DEFAULT
    )
    if violations:
        for v in violations:
            print(v, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
