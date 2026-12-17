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
        (case-insensitive).

Usage:  ``python -m scripts.check_full_refresh_false`` from the repo
        root. Exits 0 on pass, 1 on violations with a diagnostic to
        stderr.
"""

from __future__ import annotations

import sys


def check_project_default() -> list[str]:
    """Return a list of violation messages, empty on pass."""
    raise NotImplementedError("B11 M4 full_refresh scanner — project default")


def check_model_files() -> list[str]:
    """Return a list of violation messages, empty on pass."""
    raise NotImplementedError("B11 M4 full_refresh scanner — model files")


def main() -> int:
    violations = check_project_default() + check_model_files()
    if violations:
        for v in violations:
            print(v, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
