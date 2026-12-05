"""Attempt 6 — §3.1 upstream format: concatenated gzip members.

Target: data_contract.md §3.1 (gzipped line-delimited JSON). GH Archive
often serves files that are the concatenation of several gzip members
(e.g. when the hour is built by appending). RFC 1952 allows this and
treats the result as a single logical gzip stream. If ``parse_ndjson_gz``
only read the first member, we'd silently drop later events — a
textbook FM-14 ingredient (``lines_read`` understates reality).

Realistic input: a file built by concatenating two per-slice gzips of
the same hour. Decoded content is well-formed NDJSON; the only quirk
is the gzip framing.
"""

from __future__ import annotations

import gzip
import json
from typing import Any

import pytest
from _s1_helpers import (
    FakeClient,
    FakeResponse,
    install_fake_urlopen,
    make_event,
)

from osp_ingest.s1_gharchive_hour_to_gcs_parquet import ingest_hour

_BUCKET = "osp-raw-events-dev"
_HOUR = "2026-10-05-14"


def _multi_member_gzip(events: list[dict[str, Any]]) -> bytes:
    half = len(events) // 2
    first = "\n".join(json.dumps(e) for e in events[:half]) + "\n"
    second = "\n".join(json.dumps(e) for e in events[half:])
    return gzip.compress(first.encode()) + gzip.compress(second.encode())


@pytest.mark.failure_mode("FM-04")
def test_multimember_gzip_reads_all_events(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = [
        make_event("4001", "2026-10-05T14:00:00Z"),
        make_event("4002", "2026-10-05T14:15:00Z"),
        make_event("4003", "2026-10-05T14:30:00Z"),
        make_event("4004", "2026-10-05T14:45:00Z"),
    ]
    body = _multi_member_gzip(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "success", (
        f"multi-member gzip must round-trip; got {result.outcome!r} / "
        f"{result.failure_mode!r} / {result.error_message!r}"
    )
    assert result.lines_read == 4, (
        f"all 4 events across both gzip members must be read; got {result.lines_read}"
    )
    assert result.parquet_rows == 4
