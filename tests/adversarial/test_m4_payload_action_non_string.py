"""M4 attempt 3 — contract §5.1 flag derivation under non-string `payload.action`.

Target: data_contract.md §5.1 PR flag rules — each reads
``payload_action`` (extracted in `stg_events` as
``JSON_VALUE(payload, '$.action')``) and compares to a literal string.
``JSON_VALUE`` returns NULL for non-scalar JSON types (arrays,
objects). Contract §4.1 says ``payload`` is kept verbatim; §5.1's
PR flags ``COALESCE(..., FALSE)`` must then land FALSE, not NULL.

Scenario: a `PullRequestEvent` with ``payload.action`` as a JSON
*array* rather than a string (``["opened"]``). Realistic: GH Archive
occasionally emits evolving schema shapes where a field that
previously held a scalar temporarily carries an array during a
rollout; a replay through a buggy transform could also produce this.

Scope note: the downstream flag assertion is a dbt-only concern.
This attempt pins the ingest half — the payload survives round-trip
with the array preserved, so `JSON_VALUE` has well-defined input
downstream and the §5.1 COALESCE path is the only thing between the
unusual payload and `fct_events`.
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

_EXOTIC_PAYLOAD = {
    "action": ["opened"],  # JSON array, not a string
    "pull_request": {"id": 1, "number": 42},
}


def test_pr_event_with_array_action_round_trips(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = [
        make_event(
            "6001",
            "2026-10-05T14:00:00Z",
            event_type="PullRequestEvent",
            payload=_EXOTIC_PAYLOAD,
        ),
    ]
    body = gzip_json_lines(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)
    assert result.outcome == "success", (
        f"non-string payload.action should not fail ingest; got "
        f"{result.outcome!r} / {result.failure_mode!r} / "
        f"{result.error_message!r}"
    )

    blob_data = next(iter(next(iter(client.buckets.values())).blobs.values())).data
    assert blob_data is not None
    table = pq.read_table(pa.BufferReader(blob_data))
    payload_str = table.column("payload")[0].as_py()
    assert json.loads(payload_str) == _EXOTIC_PAYLOAD
