"""Dev spike (roadmap M2, cost_model.md §9 item 2).

Measures: what `dbt build --empty` bills per model. The question is whether
BigQuery's 10 MB minimum charge per query applies to a `LIMIT 0` statement
(which is what `--empty` compiles each model to). That sets the floor cost
of the planned pre-merge `dbt build --empty` CI job.

Approach: `dbt build --empty` writes per-query stats to
`dbt/target/run_results.json` via the dbt-bigquery adapter's
`adapter_response` block, including `bytes_billed`. Parse that file;
no `INFORMATION_SCHEMA` query needed.

Run from Cloud Shell (ADR 0004: no GCP credentials on the agent machine):

    DBT_PROJECT=oss-pulse-dev-2026 DBT_DATASET=osp_analytics_dev \\
      python scripts/dev_spike_dbt_empty_billing.py

Reads  dbt/target/run_results.json after running dbt.
Writes nothing but stdout.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

RUN_RESULTS = Path("dbt") / "target" / "run_results.json"
BQ_MIN_BYTES = 10 * 1024 * 1024  # 10 MB floor BigQuery charges per query


def _run_dbt_empty() -> int:
    """Invoke `dbt build --empty` through uv; return its exit code."""
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError("uv not found on PATH")
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            uv,
            "run",
            "dbt",
            "build",
            "--empty",
            "--project-dir",
            "dbt",
            "--profiles-dir",
            "dbt",
            "--target",
            "dev",
        ],
        check=False,
    ).returncode


def _rows_from_run_results() -> list[dict[str, object]]:
    data = json.loads(RUN_RESULTS.read_text(encoding="utf-8"))
    return [
        {
            "model": result["unique_id"],
            "status": result["status"],
            "bytes_billed": (result.get("adapter_response") or {}).get("bytes_billed"),
            "bytes_processed": (result.get("adapter_response") or {}).get(
                "bytes_processed"
            ),
            "slot_ms": (result.get("adapter_response") or {}).get("slot_ms"),
        }
        for result in data.get("results", [])
    ]


def main() -> int:
    exit_code = _run_dbt_empty()
    print(f"\ndbt build --empty exit code: {exit_code}\n")
    if not RUN_RESULTS.exists():
        print(f"::error::{RUN_RESULTS} not found; dbt didn't write run results.")
        return 1

    rows = _rows_from_run_results()
    print(f"{len(rows)} models/tests in run_results.json\n")
    print(f"{'model':<40} {'status':<10} {'bytes_billed':>14} {'bytes_processed':>16}")
    print("-" * 85)
    total_billed = 0
    for row in rows:
        billed = row["bytes_billed"]
        processed = row["bytes_processed"]
        billed_s = f"{billed:>14,}" if isinstance(billed, int) else f"{'—':>14}"
        processed_s = (
            f"{processed:>16,}" if isinstance(processed, int) else f"{'—':>16}"
        )
        model = str(row["model"])[:40]
        status = str(row["status"])
        print(f"{model:<40} {status:<10} {billed_s} {processed_s}")
        if isinstance(billed, int):
            total_billed += billed

    print(f"\nTotal bytes billed across all models: {total_billed:,}")
    billed_only = [
        r["bytes_billed"] for r in rows if isinstance(r["bytes_billed"], int)
    ]
    if billed_only:
        min_b, max_b = min(billed_only), max(billed_only)
        print(f"Per-model range: min={min_b:,}  max={max_b:,}")
        if min_b == BQ_MIN_BYTES:
            print(
                f"Matches BigQuery's 10 MB per-query minimum ({BQ_MIN_BYTES:,} bytes)."
            )
        elif min_b < BQ_MIN_BYTES:
            print(
                f"Below the 10 MB minimum ({BQ_MIN_BYTES:,}); "
                f"--empty may be charged differently."
            )
        else:
            print(
                f"Above the 10 MB minimum ({BQ_MIN_BYTES:,}); "
                f"unusual for a --empty run."
            )

    return 0 if exit_code == 0 else exit_code


if __name__ == "__main__":
    sys.exit(main())
