"""M4 attempt 1 — FM-07 (new event type at the ingest seam).

Target: FM-07 (data_contract.md §3.3). GitHub occasionally adds new
event types (e.g., historically `WorkflowRunEvent`, `SecretScanning...`,
`DependabotAlertEvent`). Contract §3.3 FM-07 is explicit: a new
`event_type` "Doesn't block anything." It must pass through ingest
verbatim so it can land in raw. The `accepted_values` test on
`stg_events.event_type` runs at severity `warn` with tag `alert` — the
dbt layer's alarm, not ingest's.

Realistic input: GH Archive emits a new event type the day GitHub
rolls it out, before we've updated `_EVENT_TYPES` in the dbt schema.

Scope note: the contract alarm (`accepted_values` + warn) is a dbt
test, not reachable from pytest without a live BigQuery adapter. This
attempt pins the half the contract promises at ingest: the file ingests
cleanly and the Parquet column carries the new type byte-for-byte.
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
_NEW_EVENT_TYPE = "WorkflowRunEvent"  # not on data_contract.md §4.3 whitelist


@pytest.mark.failure_mode("FM-07")
def test_unknown_event_type_passes_ingest_verbatim(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = [
        make_event("4001", "2026-10-05T14:00:00Z", event_type=_NEW_EVENT_TYPE),
        make_event("4002", "2026-10-05T14:15:00Z"),  # control: WatchEvent
    ]
    body = gzip_json_lines(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "success", (
        f"FM-07: ingest must pass unknown event_types; got {result.outcome!r} / "
        f"{result.failure_mode!r} / {result.error_message!r}"
    )

    blob_data = next(iter(next(iter(client.buckets.values())).blobs.values())).data
    assert blob_data is not None
    table = pq.read_table(pa.BufferReader(blob_data))
    # The new event type survives ingest byte-for-byte, so the dbt
    # accepted_values warn at the staging layer is the only alarm —
    # exactly what the contract promises.
    event_types = sorted(table.column("event_type").to_pylist())
    assert event_types == sorted([_NEW_EVENT_TYPE, "WatchEvent"])
