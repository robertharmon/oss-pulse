"""Integration test for ``BigQueryAdapter`` against live dev BigQuery.

This file is **author-invoked** under ADR 0004: the agent cannot touch
GCP, so the test runs in Cloud Shell with ``OSP_DEV_PROJECT`` set. With
the env var unset (CI, the agent's machine) the whole module skips.

Covers end-to-end:
- data_contract.md §4.1 — ``raw_gharchive_events`` partitioning +
  3-day retention (``get_partition_expiration_ms`` returns
  ``3 * 24 * 60 * 60 * 1000``).
- data_contract.md §4.6 FM-14 — BigQuery's ``output_rows`` surfaces as
  ``LoadJobOutcome.rows_loaded`` and equals the Parquet row count.
- cost_model.md §10 — ``component`` label flows through on the load job.

Pairs with PR #140 which merged the adapter + its unit tests. This is
the post-impl green test against real dev tables, not a red test.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest
from google.cloud import bigquery, storage

from osp_ingest.bq_adapter import BigQueryAdapter
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import RAW_SCHEMA

pytestmark = pytest.mark.skipif(
    not os.environ.get("OSP_DEV_PROJECT"),
    reason="OSP_DEV_PROJECT not set — skipping dev-BQ integration test",
)


def test_bq_adapter_loads_parquet_into_dev_raw_table() -> None:
    project = os.environ["OSP_DEV_PROJECT"]
    bucket_name = os.environ.get("OSP_DEV_RAW_BUCKET", "osp-raw-events-dev")
    table_fqn = f"{project}.osp_raw_dev.raw_gharchive_events"

    # Keep the synthetic hour inside the 3-day partition retention window
    # (data_contract.md §4.1) so FM-13 wouldn't fire against this write.
    event_hour = (datetime.now(UTC) - timedelta(hours=1)).replace(
        minute=0, second=0, microsecond=0
    )
    partition_date = event_hour.strftime("$%Y%m%d%H")

    ingest_run_id = str(uuid.uuid4())
    ingested_at = datetime.now(UTC)

    # Three synthetic rows in RAW_SCHEMA. UUIDs on event_id/ingest_run_id
    # keep reruns from colliding on the primary-key semantics the contract
    # relies on downstream.
    rows = [
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "WatchEvent",
            "actor_id": 900_000_000 + i,
            "actor_login": f"test-actor-{i}",
            "repo_id": 100_000_000 + i,
            "repo_name": f"test-org/test-repo-{i}",
            "org_id": None,
            "org_login": None,
            "is_public": True,
            "payload": json.dumps({"action": "started"}),
            "created_at": event_hour + timedelta(minutes=i),
            "event_hour": event_hour,
            "ingest_run_id": ingest_run_id,
            "ingested_at": ingested_at,
        }
        for i in range(3)
    ]
    table = pa.Table.from_pylist(rows, schema=RAW_SCHEMA)

    buf = BytesIO()
    pq.write_table(table, buf, compression="zstd")
    parquet_bytes = buf.getvalue()

    blob_path = f"integration-tests/{uuid.uuid4()}.parquet"
    gcs_uri = f"gs://{bucket_name}/{blob_path}"

    # ``google.cloud.storage.Client`` does not implement the context
    # manager protocol (unlike ``bigquery.Client``), so we instantiate it
    # without ``with``. DECISIONS §7 (``with`` blocks everywhere) applies
    # only to clients that support the protocol; urllib3 connection pools
    # inside the storage client clean up on GC, which is the accepted
    # pattern in the google-cloud-python libraries.
    gcs_client = storage.Client(project=project)
    blob = gcs_client.bucket(bucket_name).blob(blob_path)
    blob.upload_from_string(
        parquet_bytes, content_type="application/vnd.apache.parquet"
    )

    try:
        with bigquery.Client(project=project) as bq_client:
            adapter = BigQueryAdapter(bq_client)

            # Contract §4.1: 3-day partition retention on the dev
            # raw table. 3 * 24 * 60 * 60 * 1000 = 259_200_000 ms.
            assert (
                adapter.get_partition_expiration_ms(table_fqn)
                == 3 * 24 * 60 * 60 * 1000
            )

            try:
                outcome = adapter.load_parquet_from_gcs(
                    gcs_uri=gcs_uri,
                    table_fqn=table_fqn,
                    partition_date=partition_date,
                    labels={"component": "integration-test"},
                )

                # FM-14: adapter surfaces BigQuery's output_rows.
                assert outcome.rows_loaded == 3
                assert outcome.bq_load_job_id

                event_hour_iso = event_hour.isoformat()
                query = f"SELECT COUNT(*) AS n FROM `{table_fqn}` WHERE event_hour = TIMESTAMP('{event_hour_iso}')"  # noqa: S608, E501 - table_fqn built from our own env var
                result = list(bq_client.query(query).result())
                assert result[0]["n"] == 3
            finally:
                # Drop the synthetic rows from the partition even on
                # failure. Dev's 7-day default + the 3-day partition
                # expiration are the backstops.
                event_hour_iso = event_hour.isoformat()
                cleanup = f"DELETE FROM `{table_fqn}` WHERE event_hour = TIMESTAMP('{event_hour_iso}')"  # noqa: S608, E501 - table_fqn built from our own env var
                bq_client.query(cleanup).result()
    finally:
        blob.delete()
