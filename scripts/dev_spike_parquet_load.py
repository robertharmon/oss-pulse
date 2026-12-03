"""Dev spike (roadmap M2, cost_model.md §9 item 4).

Measures:
1. BigQuery can load a Zstandard-compressed Parquet file.
2. BigQuery rejects a Parquet file with NULLs in a column the destination
   schema marks as REQUIRED.

Both are preconditions for ingest's §8.3 schema design: Zstandard Parquet
on the wire, REQUIRED columns where the data contract says so.

Run from Cloud Shell (ADR 0004: no GCP credentials on the agent machine).
Application Default Credentials come from the Cloud Shell session.

    uv run --with "google-cloud-bigquery google-cloud-storage pyarrow" \\
      python scripts/dev_spike_parquet_load.py

Needs:
- The dev GCS bucket osp-raw-events-dev (Session 09, author_setup §2.2).
- osp_analytics_dev dataset write access (author's Owner role covers it;
  dbt auto-created the dataset during D2's first CI run).

Writes two throwaway objects under gs://osp-raw-events-dev/dev-spike/ and
two throwaway tables under osp-pulse-dev-2026.osp_analytics_dev, then
deletes them. Prints results to stdout.
"""

from __future__ import annotations

import contextlib
import io
import sys
import uuid
from dataclasses import dataclass

import pyarrow as pa
import pyarrow.parquet as pq
from google.api_core import exceptions as gcp_exceptions
from google.cloud import bigquery, storage

PROJECT = "oss-pulse-dev-2026"
BUCKET = "osp-raw-events-dev"
DATASET = "osp_analytics_dev"
PREFIX = "dev-spike"


@dataclass
class LoadResult:
    label: str
    succeeded: bool
    message: str
    rows_loaded: int | None
    input_file_bytes: int | None


def _build_parquet(*, nullable: bool, include_null_row: bool) -> bytes:
    """A tiny single-column Parquet file, Zstandard-compressed.

    `nullable` controls the pyarrow field's nullability; `include_null_row`
    controls whether the data itself contains a null.
    """
    field = pa.field("n", pa.int64(), nullable=nullable)
    values: list[int | None] = [1, 2, 3]
    if include_null_row:
        values = [1, None, 3]
    table = pa.Table.from_arrays(
        [pa.array(values, type=pa.int64())],
        schema=pa.schema([field]),
    )
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="zstd")
    return buffer.getvalue()


def _upload(storage_client: storage.Client, obj_name: str, data: bytes) -> str:
    blob = storage_client.bucket(BUCKET).blob(f"{PREFIX}/{obj_name}")
    blob.upload_from_string(data, content_type="application/octet-stream")
    return f"gs://{BUCKET}/{PREFIX}/{obj_name}"


def _load_to_bq(
    bq_client: bigquery.Client, label: str, gcs_uri: str, table_name: str
) -> LoadResult:
    table_ref = f"{PROJECT}.{DATASET}.{table_name}"
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        schema=[bigquery.SchemaField("n", "INT64", mode="REQUIRED")],
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    try:
        job = bq_client.load_table_from_uri(gcs_uri, table_ref, job_config=job_config)
        job.result()  # wait; raises on load failure
        return LoadResult(
            label=label,
            succeeded=True,
            message="load succeeded",
            rows_loaded=job.output_rows,
            input_file_bytes=job.input_file_bytes,
        )
    except gcp_exceptions.GoogleAPICallError as exc:
        return LoadResult(
            label=label,
            succeeded=False,
            message=f"{type(exc).__name__}: {exc}",
            rows_loaded=None,
            input_file_bytes=None,
        )


def _cleanup(
    storage_client: storage.Client,
    bq_client: bigquery.Client,
    gcs_names: list[str],
    table_names: list[str],
) -> None:
    for name in gcs_names:
        with contextlib.suppress(gcp_exceptions.NotFound):
            storage_client.bucket(BUCKET).blob(f"{PREFIX}/{name}").delete()
    for name in table_names:
        bq_client.delete_table(f"{PROJECT}.{DATASET}.{name}", not_found_ok=True)


def main() -> int:
    run_id = uuid.uuid4().hex[:8]
    print(
        f"Dev spike run {run_id} — "
        f"project={PROJECT} bucket={BUCKET} dataset={DATASET}\n"
    )

    storage_client = storage.Client(project=PROJECT)
    bq_client = bigquery.Client(project=PROJECT)

    # Case A: pyarrow field is nullable=False, all values non-null, dest REQUIRED.
    # Expected: load succeeds.
    bytes_a = _build_parquet(nullable=False, include_null_row=False)
    name_a = f"required_nonull_{run_id}.parquet"
    table_a = f"dev_spike_required_nonull_{run_id}"
    uri_a = _upload(storage_client, name_a, bytes_a)
    print(
        f"Case A — nullable=False, no nulls, Zstandard Parquet ({len(bytes_a)} bytes)"
    )
    print(f"  uploaded: {uri_a}")
    result_a = _load_to_bq(bq_client, "A", uri_a, table_a)

    # Case B: pyarrow field is nullable=True, contains a real NULL, dest REQUIRED.
    # Expected: load fails because the data violates the REQUIRED constraint.
    bytes_b = _build_parquet(nullable=True, include_null_row=True)
    name_b = f"nullable_with_null_{run_id}.parquet"
    table_b = f"dev_spike_nullable_with_null_{run_id}"
    uri_b = _upload(storage_client, name_b, bytes_b)
    print(
        f"\nCase B — nullable=True, one null row, "
        f"Zstandard Parquet ({len(bytes_b)} bytes)"
    )
    print(f"  uploaded: {uri_b}")
    result_b = _load_to_bq(bq_client, "B", uri_b, table_b)

    print("\n--- Results ---")
    for result in (result_a, result_b):
        print(f"\nCase {result.label}: {'OK' if result.succeeded else 'FAILED'}")
        print(f"  message: {result.message}")
        if result.succeeded:
            print(f"  rows_loaded: {result.rows_loaded}")
            print(f"  input_file_bytes (Zstandard): {result.input_file_bytes}")

    _cleanup(storage_client, bq_client, [name_a, name_b], [table_a, table_b])
    print("\nCleanup done.")

    # Expected outcome: A succeeds, B fails. Exit 0 only if both match expectation.
    if result_a.succeeded and not result_b.succeeded:
        print("\nExpected outcome confirmed:")
        print("  - BigQuery loads Zstandard Parquet (case A).")
        print("  - BigQuery rejects nulls into a REQUIRED column (case B).")
        return 0
    print("\nUNEXPECTED outcome — review results above and rerun.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
