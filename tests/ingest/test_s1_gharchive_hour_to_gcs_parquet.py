"""Red tests for s1 RAW_SCHEMA and parse_ndjson_gz.

Covers data_contract.md §3.1 (GH Archive format) and §4.1 (raw schema).
"""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest

from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    RAW_SCHEMA,
    events_to_arrow_table,
    gcs_blob_path_for_hour,
    parse_ndjson_gz,
    table_to_parquet_bytes,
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


# -----------------------------------------------------------------------------
# events_to_arrow_table — data_contract.md §4.1 (schema) + §3.1 (UTC `Z` ts)
# -----------------------------------------------------------------------------

_INGEST_RUN_ID = "11111111-1111-1111-1111-111111111111"
_INGESTED_AT = datetime(2026, 10, 5, 15, 7, 30, tzinfo=UTC)

# WatchEvent — has `org`. IssuesEvent — no `org`. Both carry every required
# GH Archive field named in the function's docstring.
_WATCH_PAYLOAD = {"action": "started"}
_ISSUES_PAYLOAD = {"action": "opened", "issue": {"number": 1}}

_EVENT_WITH_ORG: dict[str, Any] = {
    "id": "1001",
    "type": "WatchEvent",
    "actor": {"id": 42, "login": "octocat"},
    "repo": {"id": 7, "name": "octocat/hello-world"},
    "org": {"id": 999, "login": "octo-org"},
    "public": True,
    "created_at": "2026-10-05T14:30:15Z",
    "payload": _WATCH_PAYLOAD,
}

_EVENT_WITHOUT_ORG: dict[str, Any] = {
    "id": "1002",
    "type": "IssuesEvent",
    "actor": {"id": 43, "login": "hubot"},
    "repo": {"id": 8, "name": "octocat/spoon-knife"},
    "public": True,
    "created_at": "2026-10-05T14:45:00Z",
    "payload": _ISSUES_PAYLOAD,
}


def _as_rows(table: pa.Table) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = table.to_pylist()
    return rows


def test_events_to_arrow_table_round_trips_two_events() -> None:
    table = events_to_arrow_table(
        [_EVENT_WITH_ORG, _EVENT_WITHOUT_ORG], _INGEST_RUN_ID, _INGESTED_AT
    )
    rows = _as_rows(table)
    assert len(rows) == 2

    row0, row1 = rows[0], rows[1]

    # Event 0 — WatchEvent with org.
    assert row0["event_id"] == "1001"
    assert row0["event_type"] == "WatchEvent"
    assert row0["actor_id"] == 42
    assert row0["actor_login"] == "octocat"
    assert row0["repo_id"] == 7
    assert row0["repo_name"] == "octocat/hello-world"
    assert row0["org_id"] == 999
    assert row0["org_login"] == "octo-org"
    assert row0["is_public"] is True
    # payload is JSON-serialized to a string (pa.string()); round-trip it.
    assert json.loads(row0["payload"]) == _WATCH_PAYLOAD
    assert row0["created_at"] == datetime(2026, 10, 5, 14, 30, 15, tzinfo=UTC)
    # event_hour = created_at truncated to the hour.
    assert row0["event_hour"] == datetime(2026, 10, 5, 14, 0, 0, tzinfo=UTC)
    assert row0["ingest_run_id"] == _INGEST_RUN_ID
    assert row0["ingested_at"] == _INGESTED_AT

    # Event 1 — IssuesEvent without org: org_id / org_login null.
    assert row1["event_id"] == "1002"
    assert row1["event_type"] == "IssuesEvent"
    assert row1["actor_id"] == 43
    assert row1["actor_login"] == "hubot"
    assert row1["repo_id"] == 8
    assert row1["repo_name"] == "octocat/spoon-knife"
    assert row1["org_id"] is None
    assert row1["org_login"] is None
    assert row1["is_public"] is True
    assert json.loads(row1["payload"]) == _ISSUES_PAYLOAD
    assert row1["created_at"] == datetime(2026, 10, 5, 14, 45, 0, tzinfo=UTC)
    assert row1["event_hour"] == datetime(2026, 10, 5, 14, 0, 0, tzinfo=UTC)
    assert row1["ingest_run_id"] == _INGEST_RUN_ID
    assert row1["ingested_at"] == _INGESTED_AT


def test_events_to_arrow_table_schema_equals_raw_schema() -> None:
    table = events_to_arrow_table(
        [_EVENT_WITH_ORG, _EVENT_WITHOUT_ORG], _INGEST_RUN_ID, _INGESTED_AT
    )
    # Schema equality (types + names + nullability). pyarrow's Schema __eq__
    # compares fields; metadata is empty on both sides so no .equals() needed.
    assert table.schema == RAW_SCHEMA


def test_events_to_arrow_table_empty_input_produces_empty_table() -> None:
    table = events_to_arrow_table([], _INGEST_RUN_ID, _INGESTED_AT)
    assert table.num_rows == 0
    assert table.schema == RAW_SCHEMA


# FM-06: missing or null required field. The function's docstring names
# these required input fields; dropping any one of them must raise KeyError.
_REQUIRED_FIELD_DROPS: list[tuple[str, dict[str, Any]]] = [
    ("id", {k: v for k, v in _EVENT_WITH_ORG.items() if k != "id"}),
    ("type", {k: v for k, v in _EVENT_WITH_ORG.items() if k != "type"}),
    (
        "actor.id",
        {
            **{k: v for k, v in _EVENT_WITH_ORG.items() if k != "actor"},
            "actor": {"login": "octocat"},
        },
    ),
    (
        "repo.id",
        {
            **{k: v for k, v in _EVENT_WITH_ORG.items() if k != "repo"},
            "repo": {"name": "octocat/hello-world"},
        },
    ),
    ("public", {k: v for k, v in _EVENT_WITH_ORG.items() if k != "public"}),
    ("created_at", {k: v for k, v in _EVENT_WITH_ORG.items() if k != "created_at"}),
    ("payload", {k: v for k, v in _EVENT_WITH_ORG.items() if k != "payload"}),
]


@pytest.mark.failure_mode("FM-06")
@pytest.mark.parametrize(
    ("missing_field", "event"),
    _REQUIRED_FIELD_DROPS,
    ids=[name for name, _ev in _REQUIRED_FIELD_DROPS],
)
def test_events_to_arrow_table_raises_keyerror_on_missing_required_field(
    missing_field: str, event: dict[str, Any]
) -> None:
    with pytest.raises(KeyError):
        events_to_arrow_table([event], _INGEST_RUN_ID, _INGESTED_AT)


@pytest.mark.parametrize(
    ("created_at_str", "expected_hour"),
    [
        # End-of-hour: 14:59:59Z → event_hour = 14:00:00+00:00.
        (
            "2026-10-05T14:59:59Z",
            datetime(2026, 10, 5, 14, 0, 0, tzinfo=UTC),
        ),
        # Start-of-hour: 00:00:00Z → event_hour = 00:00:00+00:00 (same instant).
        (
            "2026-10-05T00:00:00Z",
            datetime(2026, 10, 5, 0, 0, 0, tzinfo=UTC),
        ),
    ],
    ids=["end_of_hour", "start_of_hour"],
)
def test_events_to_arrow_table_event_hour_truncates_to_hour(
    created_at_str: str, expected_hour: datetime
) -> None:
    event = {**_EVENT_WITH_ORG, "created_at": created_at_str}
    table = events_to_arrow_table([event], _INGEST_RUN_ID, _INGESTED_AT)
    assert table.to_pylist()[0]["event_hour"] == expected_hour


# -----------------------------------------------------------------------------
# gcs_blob_path_for_hour — architecture.md §2 (Hive-style layout)
# -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        # Midnight — path stays zero-padded (unlike GH Archive's URL).
        (
            "2026-10-05-00",
            "gharchive/year=2026/month=10/day=05/hour=00.parquet",
        ),
        # Mid-hour.
        (
            "2026-10-05-14",
            "gharchive/year=2026/month=10/day=05/hour=14.parquet",
        ),
        # Last hour of the day.
        (
            "2026-10-05-23",
            "gharchive/year=2026/month=10/day=05/hour=23.parquet",
        ),
        # Padding on month and day too.
        (
            "2026-01-01-09",
            "gharchive/year=2026/month=01/day=01/hour=09.parquet",
        ),
    ],
)
def test_gcs_blob_path_for_hour_formats_hive_layout(hour: str, expected: str) -> None:
    assert gcs_blob_path_for_hour(hour) == expected


@pytest.mark.parametrize(
    "bad",
    ["2026-10-05-24", "2026-10-05-xx", "2026-10-05", "05", ""],
)
def test_gcs_blob_path_for_hour_rejects_malformed(bad: str) -> None:
    # Same error shape as gharchive_hour_url (shared hour grammar).
    with pytest.raises(ValueError, match="not a YYYY-MM-DD-HH hour"):
        gcs_blob_path_for_hour(bad)


# -----------------------------------------------------------------------------
# table_to_parquet_bytes — roadmap M3 ("Parquet is Zstandard")
# -----------------------------------------------------------------------------


def _small_table() -> pa.Table:
    return events_to_arrow_table(
        [_EVENT_WITH_ORG, _EVENT_WITHOUT_ORG], _INGEST_RUN_ID, _INGESTED_AT
    )


def test_table_to_parquet_bytes_round_trips_small_table() -> None:
    table = _small_table()
    blob = table_to_parquet_bytes(table)
    assert isinstance(blob, bytes)
    assert len(blob) > 0
    read_back = pq.read_table(pa.BufferReader(blob))
    assert read_back.schema == RAW_SCHEMA
    assert read_back.equals(table)


def test_table_to_parquet_bytes_uses_zstd_compression() -> None:
    table = _small_table()
    blob = table_to_parquet_bytes(table)
    pf = pq.ParquetFile(pa.BufferReader(blob))
    assert pf.num_row_groups >= 1
    for rg_idx in range(pf.num_row_groups):
        rg = pf.metadata.row_group(rg_idx)
        for col_idx in range(rg.num_columns):
            assert rg.column(col_idx).compression == "ZSTD"


def test_table_to_parquet_bytes_empty_table_round_trips() -> None:
    empty = events_to_arrow_table([], _INGEST_RUN_ID, _INGESTED_AT)
    blob = table_to_parquet_bytes(empty)
    assert isinstance(blob, bytes)
    assert len(blob) > 0
    read_back = pq.read_table(pa.BufferReader(blob))
    assert read_back.num_rows == 0
    assert read_back.schema == RAW_SCHEMA
