"""Attempt 8 — parser robustness: ``parse_ndjson_gz`` on Unicode line separators.

Target: ``osp_ingest.s1_gharchive_hour_to_gcs_parquet.parse_ndjson_gz``.
NDJSON is ``\\n``-delimited (ndjson-spec; the module docstring says
"line-delimited JSON"), but ``str.splitlines()`` also splits on
``\\u2028`` (LINE SEPARATOR), ``\\u2029`` (PARAGRAPH SEPARATOR),
``\\x85`` (NEL), ``\\v``, ``\\f``, ``\\x1c``, ``\\x1d``, ``\\x1e`` --
all of which are legal *inside* a JSON string literal. GH Archive event
payloads routinely contain these in commit messages, issue titles and PR
descriptions, so a splitlines-based parser cuts a JSON object in half
mid-string and crashes with an unterminated-string JSONDecodeError.

Realistic input: caught by an M-01 integration run on 2026-12-17 against
real GH Archive hours; repro'd on multiple distinct hours before the
fix landed.
"""

from __future__ import annotations

import gzip
import json

from osp_ingest.s1_gharchive_hour_to_gcs_parquet import parse_ndjson_gz


def test_parse_ndjson_gz_preserves_unicode_line_separators_in_strings() -> None:
    event_a = {"id": "1", "type": "PushEvent", "payload": "two\u2028lines"}
    event_b = {"id": "2", "type": "PullRequestEvent", "payload": "ok"}
    # ensure_ascii=False so the raw U+2028 codepoint is emitted in the UTF-8
    # bytes (rather than the six-character escape ``\u2028``). GH Archive
    # serves bodies with raw non-ASCII inside string fields -- that's the
    # shape that trips ``str.splitlines()``.
    ndjson = (
        json.dumps(event_a, ensure_ascii=False)
        + "\n"
        + json.dumps(event_b, ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
    data = gzip.compress(ndjson)

    parsed = parse_ndjson_gz(data)

    assert len(parsed) == 2
    assert parsed[0]["id"] == "1"
    assert parsed[0]["payload"] == "two\u2028lines"
    assert parsed[1]["id"] == "2"
