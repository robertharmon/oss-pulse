"""Dev-spike measurement: run s1 locally against a real GH Archive hour.

Reads: https://data.gharchive.org/<hour>.json.gz (public, no auth).
Writes: Zstandard Parquet to a local file (no GCS upload — no credential
    needed, so this runs on any machine before the dev project exists).

Purpose: tick the open ``docs/roadmap.md`` M3 s1+s2 sub-bullet
"the local runtime and memory for one hour are recorded." Prints wall
time per stage, Python-allocator peak via ``tracemalloc``, bytes
downloaded, lines parsed, Parquet rows and Parquet bytes on disk.

Usage:
    uv run python -m scripts.dev_spike_ingest_hour_local <YYYY-MM-DD-HH> <out.parquet>

Chains fetch_hour → parse_ndjson_gz → validate_batch → events_to_arrow_table
→ table_to_parquet_bytes; deliberately skips upload_parquet so no GCP
credential is involved. See ``ingest_hour`` for the production chain
including upload.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import tracemalloc
import uuid
from datetime import UTC, datetime
from pathlib import Path

from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    events_to_arrow_table,
    fetch_hour,
    gharchive_hour_url,
    parse_ndjson_gz,
    table_to_parquet_bytes,
    validate_batch,
)

_HOUR_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})")


def _expected_hour(hour: str) -> datetime:
    match = _HOUR_RE.fullmatch(hour)
    if match is None or int(match.group(4)) > 23:
        raise ValueError(f"not a YYYY-MM-DD-HH hour: {hour!r}")
    y, mo, d, h = (int(x) for x in match.groups())
    return datetime(y, mo, d, h, tzinfo=UTC)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hour", help="Target hour in YYYY-MM-DD-HH form.")
    parser.add_argument(
        "output", type=Path, help="Local .parquet path to write the result to."
    )
    args = parser.parse_args(argv)

    tracemalloc.start()
    overall_start = time.perf_counter()

    t0 = time.perf_counter()
    body = fetch_hour(args.hour)
    t_fetch = time.perf_counter() - t0

    t0 = time.perf_counter()
    events = parse_ndjson_gz(body)
    t_parse = time.perf_counter() - t0

    expected_hour = _expected_hour(args.hour)
    t0 = time.perf_counter()
    validate_batch(events, expected_hour=expected_hour)
    t_validate = time.perf_counter() - t0

    ingest_run_id = str(uuid.uuid4())
    ingested_at = datetime.now(UTC)

    t0 = time.perf_counter()
    table = events_to_arrow_table(
        events, ingest_run_id=ingest_run_id, ingested_at=ingested_at
    )
    t_transform = time.perf_counter() - t0

    t0 = time.perf_counter()
    parquet_bytes = table_to_parquet_bytes(table)
    t_serialize = time.perf_counter() - t0

    args.output.write_bytes(parquet_bytes)
    overall = time.perf_counter() - overall_start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    print(f"Hour:           {args.hour}  URL: {gharchive_hour_url(args.hour)}")
    print(f"Bytes gz:       {len(body):>12,}")
    print(f"Lines parsed:   {len(events):>12,}")
    print(f"Parquet rows:   {table.num_rows:>12,}")
    print(f"Parquet bytes:  {len(parquet_bytes):>12,}")
    print(f"Output path:    {args.output.resolve()}")
    print(f"Peak Python mem:{peak:>12,} bytes ({peak / 1024 / 1024:>6.1f} MiB)")
    print("--- Timings (seconds) ---")
    print(f"  fetch:         {t_fetch:>7.3f}")
    print(f"  parse:         {t_parse:>7.3f}")
    print(f"  validate (GE): {t_validate:>7.3f}")
    print(f"  transform:     {t_transform:>7.3f}")
    print(f"  serialize:     {t_serialize:>7.3f}")
    print(f"  total:         {overall:>7.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
