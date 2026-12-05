"""Attempt 1 — FM-06 via a nested-required null.

Target: FM-06 (data_contract.md §3.3). validate_batch checks that each
required TOP-level field (``actor``, ``repo``, ``created_at``, etc.) is
not null — but a required BigQuery column can also go null via a nested
field, e.g. ``actor.id``. The contract treats that as FM-06:
"a ``REQUIRED`` raw column would be null". Here ``actor`` is present but
``actor.id`` is ``null``; ``repo.id`` is present and valid.

Realistic input: GH Archive events published before the modern actor
schema sometimes recorded anonymous actors as ``{"id": null, ...}``.
Current public events don't carry this shape, but a backfill or replay
of old data can.
"""

from __future__ import annotations

from typing import Any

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


@pytest.mark.failure_mode("FM-06")
@pytest.mark.xfail(
    strict=True,
    reason=(
        "FM-06 nested-null not enforced by validate_batch; "
        "fix PR to follow — remove this marker when it lands"
    ),
)
def test_null_actor_id_is_detected_as_fm06(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events: list[dict[str, Any]] = [
        make_event("1001", "2026-10-05T14:00:00Z"),
        make_event(
            "1002",
            "2026-10-05T14:15:00Z",
            actor={"id": None, "login": "ghost"},  # anonymous-actor shape
        ),
        make_event("1003", "2026-10-05T14:30:00Z"),
    ]
    body = gzip_json_lines(events)

    install_fake_urlopen(monkeypatch, lambda u, timeout=None: FakeResponse(body))

    client = FakeClient()
    result = ingest_hour(_HOUR, gcs_client=client, bucket_name=_BUCKET)

    # Contract §3.3: "A record lacks `id`, `type`, `actor`, `repo` or
    # `created_at`, or a `REQUIRED` raw column would be null" → FM-06.
    # Ingest must fail, and must not write a Parquet file carrying a
    # null in a REQUIRED column that the BigQuery load will reject.
    assert result.outcome == "failed", (
        f"expected failed outcome on null actor.id (FM-06), got {result.outcome!r}"
    )
    assert result.failure_mode == "FM-06", (
        f"expected FM-06 on null actor.id, got {result.failure_mode!r}"
    )
    assert client.buckets == {}, "no Parquet should be uploaded on FM-06"
