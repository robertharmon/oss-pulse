"""Attempt 3 — M-01 at the ingest layer.

Target: M-01 (data_contract.md §5.9). Ingesting the same hour a second
time must produce raw rows with the same row count and the same
column values, excluding ``ingest_run_id`` and ``ingested_at`` which
change on every load by design. (M-01's downstream clauses — same
checksums in staging/fact/marts — are dbt-level; this attempt is
scoped to what s1 can observe before BQ exists.)

Realistic input: a scheduled run of an hour, followed by a manual
replay of the same hour the same day (RUNBOOK §3.1).
"""

from __future__ import annotations

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest
from _s1_helpers import (
    FakeClient,
    FakeResponse,
    gzip_json_lines,
    install_fake_urlopen,
    make_event,
)

from osp_ingest.s1_gharchive_hour_to_gcs_parquet import ingest_hour

_BUCKET = "osp-raw-events-dev"
_HOUR = "2026-10-05-14"


def _read_parquet(data: bytes) -> pa.Table:
    return pq.read_table(pa.BufferReader(data))


@pytest.mark.metamorphic("M-01")
def test_same_hour_ingested_twice_produces_identical_payload_columns(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = [
        make_event("9001", "2026-10-05T14:00:00Z"),
        make_event(
            "9002",
            "2026-10-05T14:30:00Z",
            event_type="IssuesEvent",
            payload={"action": "opened"},
        ),
        make_event("9003", "2026-10-05T14:45:00Z"),
    ]
    body = gzip_json_lines(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client_a = FakeClient()
    result_a = ingest_hour(_HOUR, gcs_client=client_a, bucket_name=_BUCKET)

    client_b = FakeClient()
    result_b = ingest_hour(_HOUR, gcs_client=client_b, bucket_name=_BUCKET)

    assert result_a.outcome == "success"
    assert result_b.outcome == "success"
    assert result_a.lines_read == result_b.lines_read
    assert result_a.parquet_rows == result_b.parquet_rows

    # The two Parquet uploads differ only on `ingest_run_id` and
    # `ingested_at`. Every other column must be byte-equal row-for-row.
    blob_a = next(iter(client_a.buckets.values())).blobs
    blob_b = next(iter(client_b.buckets.values())).blobs
    (data_a,) = (b.data for b in blob_a.values())
    (data_b,) = (b.data for b in blob_b.values())
    assert data_a is not None and data_b is not None

    t_a = _read_parquet(data_a).drop(["ingest_run_id", "ingested_at"])
    t_b = _read_parquet(data_b).drop(["ingest_run_id", "ingested_at"])
    assert t_a.equals(t_b), "M-01: replay must produce identical rows modulo load cols"
