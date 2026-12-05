"""Attempt 4 — FM-08 at the ingest layer.

Target: FM-08 (data_contract.md §3.3). Contract says a new unknown
field inside ``payload`` is kept verbatim with no action required.
Readers that don't know the key just don't see it. Ingest must not
drop, rename, or re-shape the payload.

Realistic input: GitHub adds a key to ``payload.pull_request`` (they
do this routinely without bumping a version). Here the payload also
carries deep nesting, nulls, arrays of mixed types, and Unicode — all
present in real GH Archive data.
"""

from __future__ import annotations

import json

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


@pytest.mark.failure_mode("FM-08")
def test_unknown_payload_fields_pass_through_verbatim(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    exotic_payload = {
        "action": "opened",
        # A never-before-seen key: ingest must not care.
        "new_github_field_2027": {
            "nested": {"deeper": [1, "two", None, 3.14]},
            "emoji": "✨ hello 世界 🚀",
            "null_ok": None,
        },
        "pull_request": {"id": 1, "number": 42},
    }
    events = [
        make_event(
            "7001",
            "2026-10-05T14:00:00Z",
            event_type="PullRequestEvent",
            payload=exotic_payload,
        ),
    ]
    body = gzip_json_lines(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)
    assert result.outcome == "success", (
        f"FM-08: unknown payload fields should not fail ingest; got "
        f"{result.outcome!r} / {result.failure_mode!r} / {result.error_message!r}"
    )

    # Round-trip the payload column and confirm every input key survives.
    blob_data = next(iter(next(iter(client.buckets.values())).blobs.values())).data
    assert blob_data is not None
    table = pq.read_table(pa.BufferReader(blob_data))
    payload_str = table.column("payload")[0].as_py()
    assert json.loads(payload_str) == exotic_payload
