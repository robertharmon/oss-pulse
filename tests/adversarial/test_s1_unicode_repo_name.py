"""Attempt 5 — contract §4.1 ``repo_name`` as STRING.

Target: data_contract.md §4.1 column ``repo_name`` (STRING, nullable).
Parquet is UTF-8; BigQuery STRING is UTF-8; the pipeline must land a
repo name with non-ASCII code points (emoji, CJK, right-to-left) byte-
for-byte. "Byte-for-byte" matters because a silent re-encoding would
break R-02's grouping on repo identity downstream.

Realistic input: many popular GH repos use non-ASCII names
(e.g. ``simplified-chinese/中文教程``); emoji in branch names and
commit messages are common; GitHub allows a repo name in any Unicode
script.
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

# A repo_name with CJK, emoji, combining marks, and RTL text.
_UNICODE_REPO_NAME = "octo-org/中文-‮RTL-🚀-café"


@pytest.mark.failure_mode("FM-08")  # closest-ID; unicode isn't its own FM
def test_unicode_repo_name_round_trips_through_parquet(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = [
        make_event(
            "8001",
            "2026-10-05T14:00:00Z",
            repo={"id": 123, "name": _UNICODE_REPO_NAME},
        ),
    ]
    body = gzip_json_lines(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "success", (
        f"Unicode repo_name should ingest cleanly; got {result.outcome!r} / "
        f"{result.failure_mode!r}"
    )
    blob_data = next(iter(next(iter(client.buckets.values())).blobs.values())).data
    assert blob_data is not None
    table = pq.read_table(pa.BufferReader(blob_data))
    assert table.column("repo_name")[0].as_py() == _UNICODE_REPO_NAME
