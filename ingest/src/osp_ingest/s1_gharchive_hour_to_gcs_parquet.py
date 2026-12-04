"""Stage 1 — Fetch one GH Archive hour, validate it, write Zstandard Parquet to GCS.

Reads:  https://data.gharchive.org/<YYYY-MM-DD-H>.json.gz (unpadded hour).
Writes: gs://osp-raw-events-<env>/gharchive/year=YYYY/month=MM/day=DD/hour=HH.parquet

Spec: docs/data_contract.md §3 (upstream) and §4.1 (raw schema). The fetch,
Great Expectations validation, and Parquet write steps land in later PRs
under roadmap M3.
"""

import re
from typing import Any

# pyarrow ships no py.typed marker; stubs live in a separate third-party
# package we chose not to add.
import pyarrow as pa  # type: ignore[import-untyped]

_PROJECT_HOUR = re.compile(r"(\d{4}-\d{2}-\d{2})-(\d{2})")


# RAW_SCHEMA is the BigQuery-facing schema for raw_gharchive_events
# (data_contract.md §4.1). REQUIRED (``nullable=False``) matches the
# contract's non-nullable columns; the load job rejects nulls there
# (DECISIONS §6, fail-fast). STUB: the green commit fills in all 14 fields.
RAW_SCHEMA: pa.Schema = pa.schema([])


def gharchive_hour_url(hour: str) -> str:
    """Return GH Archive's URL for a project hour string like ``2026-11-10-05``.

    The project writes hours zero-padded; GH Archive's URLs use the unpadded
    hour (data contract §3.1), so ``-05`` becomes ``-5``.
    """
    match = _PROJECT_HOUR.fullmatch(hour)
    if match is None or int(match.group(2)) > 23:
        raise ValueError(f"not a YYYY-MM-DD-HH hour: {hour!r}")
    return f"https://data.gharchive.org/{match.group(1)}-{int(match.group(2))}.json.gz"


def parse_ndjson_gz(data: bytes) -> list[dict[str, Any]]:
    """Decompress gzipped line-delimited JSON and return one dict per event.

    Each line of the decompressed body is one GH Archive event
    (data_contract.md §3.1). No transformation: returned dicts carry
    whatever keys GH Archive sent, verbatim. Shape-checking happens later,
    in the Great Expectations suite (FM-06, FM-09, FM-12).
    """
    raise NotImplementedError
