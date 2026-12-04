"""Red tests for s1 RAW_SCHEMA and parse_ndjson_gz.

Covers data_contract.md §3.1 (GH Archive format) and §4.1 (raw schema).
"""

from __future__ import annotations

import gzip
import json

import pyarrow as pa  # type: ignore[import-untyped]
import pytest

from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    RAW_SCHEMA,
    parse_ndjson_gz,
)

# -----------------------------------------------------------------------------
# RAW_SCHEMA — data_contract.md §4.1
# -----------------------------------------------------------------------------

# Contract §4.1 column table, in declaration order. `payload` is JSON in the
# contract; pyarrow has no first-class JSON dtype, so the ingest schema uses
# pa.string() for payload — BigQuery's load job accepts a JSON column from a
# stringified JSON value on load. Comment required by the task spec.
_CONTRACT_FIELDS: list[tuple[str, pa.DataType, bool]] = [
    ("event_id", pa.string(), False),
    ("event_type", pa.string(), False),
    ("actor_id", pa.int64(), False),
    ("actor_login", pa.string(), True),
    ("repo_id", pa.int64(), False),
    ("repo_name", pa.string(), True),
    ("org_id", pa.int64(), True),
    ("org_login", pa.string(), True),
    ("is_public", pa.bool_(), False),
    # payload: JSON in the contract, encoded as pa.string() here (see note above).
    ("payload", pa.string(), True),
    ("created_at", pa.timestamp("us", tz="UTC"), False),
    ("event_hour", pa.timestamp("us", tz="UTC"), False),
    ("ingest_run_id", pa.string(), False),
    ("ingested_at", pa.timestamp("us", tz="UTC"), False),
]


def test_raw_schema_has_fourteen_fields() -> None:
    assert len(RAW_SCHEMA) == 14


def test_raw_schema_field_names_in_contract_order() -> None:
    expected_names = [name for name, _type, _null in _CONTRACT_FIELDS]
    assert RAW_SCHEMA.names == expected_names


@pytest.mark.parametrize(
    ("name", "arrow_type", "nullable"),
    _CONTRACT_FIELDS,
    ids=[name for name, _t, _n in _CONTRACT_FIELDS],
)
def test_raw_schema_field_type_and_nullability(
    name: str, arrow_type: pa.DataType, nullable: bool
) -> None:
    # Assert presence first so an empty/partial RAW_SCHEMA fails on an
    # AssertionError rather than pyarrow's KeyError from .field(name).
    assert name in RAW_SCHEMA.names, (
        f"RAW_SCHEMA is missing contract section 4.1 column {name!r}"
    )
    field = RAW_SCHEMA.field(name)
    assert field.type == arrow_type
    assert field.nullable is nullable


# -----------------------------------------------------------------------------
# parse_ndjson_gz — data_contract.md §3.1 (gzipped line-delimited JSON)
# -----------------------------------------------------------------------------

_WATCH_EVENT = {
    "id": "1001",
    "type": "WatchEvent",
    "actor": {"id": 42, "login": "octocat"},
    "repo": {"id": 7, "name": "octocat/hello-world"},
    "payload": {"action": "started"},
    "public": True,
    "created_at": "2026-11-10T05:00:00Z",
}

_ISSUES_EVENT = {
    "id": "1002",
    "type": "IssuesEvent",
    "actor": {"id": 43, "login": "hubot"},
    "repo": {"id": 8, "name": "octocat/spoon-knife"},
    "payload": {"action": "opened", "issue": {"number": 1}},
    "public": True,
    "created_at": "2026-11-10T05:00:01Z",
}


def _gzip_lines(objs: list[dict[str, object]], trailing_newline: bool = False) -> bytes:
    body = "\n".join(json.dumps(o) for o in objs)
    if trailing_newline:
        body += "\n"
    return gzip.compress(body.encode("utf-8"))


def test_parse_ndjson_gz_roundtrips_two_events() -> None:
    data = _gzip_lines([_WATCH_EVENT, _ISSUES_EVENT])
    result = parse_ndjson_gz(data)
    assert isinstance(result, list)
    assert len(result) == 2
    assert all(isinstance(r, dict) for r in result)
    # Every key/value from the input appears verbatim in the output.
    for original, parsed in zip([_WATCH_EVENT, _ISSUES_EVENT], result, strict=True):
        for key, value in original.items():
            assert parsed[key] == value


def test_parse_ndjson_gz_empty_body_yields_empty_list() -> None:
    assert parse_ndjson_gz(gzip.compress(b"")) == []


def test_parse_ndjson_gz_tolerates_trailing_newline() -> None:
    data = _gzip_lines([_WATCH_EVENT, _ISSUES_EVENT], trailing_newline=True)
    result = parse_ndjson_gz(data)
    assert len(result) == 2


def test_parse_ndjson_gz_rejects_non_gzip_input() -> None:
    # Fail-fast on malformed input (DECISIONS §6). stdlib gzip raises
    # BadGzipFile on bad magic bytes; the test is narrow enough that the
    # stub's NotImplementedError propagates as a test failure (not a pass).
    with pytest.raises(gzip.BadGzipFile):
        parse_ndjson_gz(b"not gzipped at all")
