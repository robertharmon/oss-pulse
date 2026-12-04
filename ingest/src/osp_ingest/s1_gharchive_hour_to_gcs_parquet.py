"""Stage 1 — Fetch one GH Archive hour, validate it, write Zstandard Parquet to GCS.

Reads:  https://data.gharchive.org/<YYYY-MM-DD-H>.json.gz (unpadded hour).
Writes: gs://osp-raw-events-<env>/gharchive/year=YYYY/month=MM/day=DD/hour=HH.parquet

Spec: docs/data_contract.md §3 (upstream) and §4.1 (raw schema). The fetch,
Great Expectations validation, and Parquet write steps land in later PRs
under roadmap M3; this module currently holds only the pure URL helper
migrated from the D1 walking-skeleton module.
"""

import re

_PROJECT_HOUR = re.compile(r"(\d{4}-\d{2}-\d{2})-(\d{2})")


def gharchive_hour_url(hour: str) -> str:
    """Return GH Archive's URL for a project hour string like ``2026-11-10-05``.

    The project writes hours zero-padded; GH Archive's URLs use the unpadded
    hour (data contract §3.1), so ``-05`` becomes ``-5``.
    """
    match = _PROJECT_HOUR.fullmatch(hour)
    if match is None or int(match.group(2)) > 23:
        raise ValueError(f"not a YYYY-MM-DD-HH hour: {hour!r}")
    return f"https://data.gharchive.org/{match.group(1)}-{int(match.group(2))}.json.gz"
