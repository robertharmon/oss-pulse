"""Attempt 2 — FM-10 / M-06 at the ingest layer.

Target: FM-10 (data_contract.md §3.3) and M-06 (§5.9). Contract says
raw keeps duplicates (``raw_gharchive_events`` has no ``unique`` test);
staging dedupes. At ingest, a file with two lines sharing an
``event_id`` must land both — i.e. ``lines_read == parquet_rows == 2``
so downstream can count the duplicates (R-02).

Realistic input: GH Archive has shipped duplicated event rows in hours
historically (public issue trackers). A replay or a race between the
archiver's writers could easily produce the same ``event_id`` twice on
one hour.
"""

from __future__ import annotations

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


@pytest.mark.failure_mode("FM-10")
@pytest.mark.metamorphic("M-06")
def test_duplicate_event_id_within_hour_is_preserved_in_raw(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    # Two events with the same `id`, same hour. Second is otherwise a
    # near-copy; contract says raw accepts both.
    events = [
        make_event("5001", "2026-10-05T14:00:00Z"),
        make_event("5001", "2026-10-05T14:30:00Z"),  # same id, same hour
        make_event("5002", "2026-10-05T14:45:00Z"),
    ]
    body = gzip_json_lines(events)
    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "success", (
        f"raw must accept duplicates (FM-10); got {result.outcome!r} "
        f"failure_mode={result.failure_mode!r}"
    )
    # R-01 invariant at ingest: lines_read == parquet_rows == 3.
    assert result.lines_read == 3
    assert result.parquet_rows == 3
