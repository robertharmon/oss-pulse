"""M4 attempt 2 — contract §4.1 `payload` + §5.1 PR flags under `payload = {}`.

Target: data_contract.md §4.1 (`payload` JSON column, nullable) and
§5.1 (the three PR flags read `JSON_VALUE(payload, '$.action')`).

Scenario: a `PullRequestEvent` whose `payload` is an empty object
``{}`` — no ``action`` key. Realistic: GitHub has shipped
PullRequestEvent variants with nested structure but omitting
``action`` entirely during the early rollout of a new API shape, and
a replay through a transform-with-a-bug could also strip it. Here the
field is present but empty, which clears FM-06's top-level not-null
check (the dict is present) and tests the §5.1 contract clause that
says each PR flag is ``COALESCE(... AND payload_action = <lit>, FALSE)``
— a null ``payload_action`` must land as FALSE, not NULL, in
`fct_events`.

Scope note: the downstream flag assertion is covered by the dbt unit
test `test_pr_event_with_null_payload_action_all_pr_flags_false` in
``dbt/models/core/_unit_tests.yml``. This attempt pins the ingest
half: the empty payload survives round-trip as the JSON literal
``"{}"`` on the raw row, so `JSON_VALUE` has well-defined input
downstream.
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


def test_empty_payload_object_round_trips_for_pr_event(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = [
        make_event(
            "5001",
            "2026-10-05T14:00:00Z",
            event_type="PullRequestEvent",
            payload={},
        ),
    ]
    body = gzip_json_lines(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)
    assert result.outcome == "success", (
        f"empty payload {{}} should not fail ingest; got {result.outcome!r} / "
        f"{result.failure_mode!r} / {result.error_message!r}"
    )

    blob_data = next(iter(next(iter(client.buckets.values())).blobs.values())).data
    assert blob_data is not None
    table = pq.read_table(pa.BufferReader(blob_data))
    payload_str = table.column("payload")[0].as_py()
    # Normalize whitespace so the comparison is robust to json.dumps's
    # default separators without binding to them.
    assert json.loads(payload_str) == {}
