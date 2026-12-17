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
    BatchQualityError,
    EmptyFileError,
    IngestResult,
    MissingHourError,
    MissingRequiredFieldError,
    OutOfHourEventError,
    TransientFetchError,
    TruncatedDownloadError,
    events_to_arrow_table,
    fetch_hour,
    gcs_blob_path_for_hour,
    ingest_hour,
    parse_ndjson_gz,
    table_to_parquet_bytes,
    upload_parquet,
    validate_batch,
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


def test_parse_ndjson_gz_preserves_unicode_line_separators_in_strings() -> None:
    """GH Archive event payloads can contain ``\\u2028`` (LINE SEPARATOR) and
    other Unicode line separators inside string fields — commit messages,
    issue titles, PR descriptions commonly do. NDJSON is ``\\n``-delimited
    (ndjson-spec; this module's docstring says "line-delimited JSON"); the
    parser must split on ``\\n`` only, not on every Unicode line boundary
    the way ``str.splitlines()`` does.

    Regression: an M-01 integration run on 2026-12-17 against real GH
    Archive hours crashed with
    ``JSONDecodeError('Unterminated string starting at: line 1 column N')``
    on multiple distinct hours — ``splitlines()`` was splitting inside a
    string value at ``\\u2028``/``\\u2029``/``\\x85``/etc., producing a
    broken first "line" with an unterminated JSON string.
    """
    event_a = {"id": "1", "type": "PushEvent", "payload": "two\u2028lines"}
    event_b = {"id": "2", "type": "PullRequestEvent", "payload": "ok"}
    # ensure_ascii=False so the raw U+2028 codepoint is emitted in the UTF-8
    # bytes (rather than the six-character escape ``\u2028``). GH Archive
    # serves bodies with raw non-ASCII inside string fields — that's the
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


# -----------------------------------------------------------------------------
# fetch_hour — data_contract.md §3.3 (FM-01, FM-03, FM-04, FM-05)
# -----------------------------------------------------------------------------

from urllib.error import HTTPError, URLError  # noqa: E402
from urllib.request import Request  # noqa: E402

_HOUR = "2026-10-05-14"
_URL = "https://data.gharchive.org/2026-10-05-14.json.gz"


class _FakeResponse:
    """Minimal urlopen-style response object used by the fetch_hour tests."""

    def __init__(
        self,
        body: bytes,
        headers: dict[str, str] | None = None,
        status: int = 200,
    ) -> None:
        self._body = body
        self.headers = headers or {"Content-Length": str(len(body))}
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *a: object) -> None:
        return None


def _install_urlopen(
    monkeypatch: pytest.MonkeyPatch, fake: Any
) -> list[tuple[Any, ...]]:
    """Patch the module's `urlopen` with `fake`, return a call-log list."""
    calls: list[tuple[Any, ...]] = []

    def wrapper(url: Any, timeout: Any = None) -> Any:
        calls.append((url, timeout))
        return fake(url, timeout=timeout)

    # raising=False: the stub doesn't yet import `urlopen` into the module
    # namespace; the green impl will. Without this flag, the pre-green test
    # errors out on the patch rather than failing red on `fetch_hour`'s
    # NotImplementedError.
    monkeypatch.setattr(
        "osp_ingest.s1_gharchive_hour_to_gcs_parquet.urlopen",
        wrapper,
        raising=False,
    )
    return calls


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Zero out backoff sleeps so the retry suite stays fast."""
    # Patch the stdlib `time.sleep` directly: works whether the module
    # does `import time` or `from time import sleep`, and avoids a
    # resolution error against the stub (which imports neither yet).
    import time as _time

    monkeypatch.setattr(_time, "sleep", lambda _s: None)


# --- Happy path -------------------------------------------------------------


def test_fetch_hour_returns_body_on_200(monkeypatch: pytest.MonkeyPatch) -> None:
    body = b"hello\nworld"

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(body)

    _install_urlopen(monkeypatch, fake)
    assert fetch_hour(_HOUR) == body


# --- Hour grammar validation ------------------------------------------------


@pytest.mark.parametrize("bad", ["2026-10-05-24", "2026-10-05-xx", "nope"])
def test_fetch_hour_rejects_malformed_hour(
    bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_urlopen(monkeypatch, lambda u, timeout=None: _FakeResponse(b"xx"))
    with pytest.raises(ValueError, match="not a YYYY-MM-DD-HH hour"):
        fetch_hour(bad)
    assert calls == []  # validation happens before any HTTP.


# --- FM-01: 404 -------------------------------------------------------------


@pytest.mark.failure_mode("FM-01")
def test_fetch_hour_404_raises_missing_hour_not_retried(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        raise HTTPError(_URL, 404, "Not Found", {}, None)  # type: ignore[arg-type]

    calls = _install_urlopen(monkeypatch, fake)
    with pytest.raises(MissingHourError):
        fetch_hour(_HOUR, max_retries=3)
    assert len(calls) == 1


# --- FM-03: 5xx, network error, timeout -------------------------------------


@pytest.mark.failure_mode("FM-03")
def test_fetch_hour_5xx_retries_then_transient(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        raise HTTPError(_URL, 503, "Service Unavailable", {}, None)  # type: ignore[arg-type]

    calls = _install_urlopen(monkeypatch, fake)
    with pytest.raises(TransientFetchError):
        fetch_hour(_HOUR, max_retries=3)
    assert len(calls) == 3


@pytest.mark.failure_mode("FM-03")
def test_fetch_hour_5xx_recovers_on_second_attempt(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    body = b"ok-after-retry"
    attempts: list[int] = []

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        attempts.append(1)
        if len(attempts) == 1:
            raise HTTPError(_URL, 500, "boom", {}, None)  # type: ignore[arg-type]
        return _FakeResponse(body)

    _install_urlopen(monkeypatch, fake)
    assert fetch_hour(_HOUR, max_retries=3) == body
    assert len(attempts) == 2


@pytest.mark.failure_mode("FM-03")
def test_fetch_hour_network_error_retries_then_transient(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        raise URLError("dns fail")

    calls = _install_urlopen(monkeypatch, fake)
    with pytest.raises(TransientFetchError):
        fetch_hour(_HOUR, max_retries=3)
    assert len(calls) == 3


@pytest.mark.failure_mode("FM-03")
def test_fetch_hour_timeout_retries_then_transient(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        raise TimeoutError()

    calls = _install_urlopen(monkeypatch, fake)
    with pytest.raises(TransientFetchError):
        fetch_hour(_HOUR, max_retries=3)
    assert len(calls) == 3


# --- FM-04: truncation ------------------------------------------------------


@pytest.mark.failure_mode("FM-04")
def test_fetch_hour_truncation_retries_then_truncated(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(b"hi", headers={"Content-Length": "10"})

    calls = _install_urlopen(monkeypatch, fake)
    with pytest.raises(TruncatedDownloadError):
        fetch_hour(_HOUR, max_retries=3)
    assert len(calls) == 3


# --- FM-05: empty body ------------------------------------------------------


@pytest.mark.failure_mode("FM-05")
def test_fetch_hour_empty_body_not_retried(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(b"", headers={"Content-Length": "0"})

    calls = _install_urlopen(monkeypatch, fake)
    with pytest.raises(EmptyFileError):
        fetch_hour(_HOUR, max_retries=3)
    assert len(calls) == 1


# --- Unexpected non-404 4xx: no retry, surfaced as TransientFetchError ------


def test_fetch_hour_unexpected_4xx_not_retried(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        raise HTTPError(_URL, 418, "I'm a teapot", {}, None)  # type: ignore[arg-type]

    calls = _install_urlopen(monkeypatch, fake)
    with pytest.raises(TransientFetchError):
        fetch_hour(_HOUR, max_retries=3)
    assert len(calls) == 1


# Regression: GH Archive returns 403 to urllib's default User-Agent
# ("Python-urllib/3.11"). fetch_hour must identify the client with an
# explicit User-Agent, which means passing a `Request` object to urlopen.
def test_fetch_hour_sends_user_agent(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    captured: list[Any] = []

    def fake(url_or_req: Any, timeout: Any = None) -> _FakeResponse:
        captured.append(url_or_req)
        # A non-empty body so fetch_hour doesn't hit FM-05 or FM-04 and
        # loop retrying before the assertion.
        return _FakeResponse(b"some-gzipped-bytes")

    monkeypatch.setattr(
        "osp_ingest.s1_gharchive_hour_to_gcs_parquet.urlopen",
        fake,
        raising=False,
    )

    fetch_hour(_HOUR)

    assert len(captured) == 1
    req = captured[0]
    assert isinstance(req, Request), (
        f"fetch_hour must pass a urllib.request.Request so headers travel; "
        f"got {type(req).__name__}"
    )
    ua = req.get_header("User-agent")  # urllib normalizes header names to Title-case
    assert ua is not None, "fetch_hour must set a User-Agent header"
    assert "oss-pulse" in ua.lower(), (
        f"User-Agent should identify the project; got {ua!r}"
    )


# -----------------------------------------------------------------------------
# upload_parquet — architecture.md §2 and access_matrix.md §4
# -----------------------------------------------------------------------------

import dataclasses  # noqa: E402

from google.api_core.exceptions import ServiceUnavailable  # noqa: E402

_BUCKET = "osp-raw-events-dev"
_BLOB_PATH = "gharchive/year=2026/month=10/day=05/hour=14.parquet"


@dataclasses.dataclass
class _FakeBlob:
    name: str
    bucket_name: str
    content_type: str | None = None
    data: bytes | None = None
    _raise_on_upload: BaseException | None = None

    def upload_from_string(self, data: bytes, content_type: str | None = None) -> None:
        if self._raise_on_upload is not None:
            raise self._raise_on_upload
        self.data = data
        self.content_type = content_type


@dataclasses.dataclass
class _FakeBucket:
    name: str
    blobs: dict[str, _FakeBlob] = dataclasses.field(default_factory=dict)
    _raise_on_upload: BaseException | None = None

    def blob(self, path: str) -> _FakeBlob:
        # Mirror GCS semantics: `bucket.blob(path)` returns a reference; a
        # fresh upload at the same path overwrites the stored blob.
        b = _FakeBlob(
            name=path,
            bucket_name=self.name,
            _raise_on_upload=self._raise_on_upload,
        )
        self.blobs[path] = b
        return b


@dataclasses.dataclass
class _FakeClient:
    buckets: dict[str, _FakeBucket] = dataclasses.field(default_factory=dict)
    raise_on_upload: BaseException | None = None

    def bucket(self, name: str) -> _FakeBucket:
        if name not in self.buckets:
            self.buckets[name] = _FakeBucket(
                name=name, _raise_on_upload=self.raise_on_upload
            )
        return self.buckets[name]


def test_upload_parquet_returns_gs_uri() -> None:
    client = _FakeClient()
    uri = upload_parquet(client, _BUCKET, _BLOB_PATH, b"payload-bytes")
    assert uri == f"gs://{_BUCKET}/{_BLOB_PATH}"


def test_upload_parquet_writes_data_and_content_type() -> None:
    client = _FakeClient()
    data = b"some-parquet-bytes"
    upload_parquet(client, _BUCKET, _BLOB_PATH, data)

    # Exactly one bucket, with the right name.
    assert list(client.buckets.keys()) == [_BUCKET]
    bucket = client.buckets[_BUCKET]
    # Exactly one blob, at the right path.
    assert list(bucket.blobs.keys()) == [_BLOB_PATH]
    blob = bucket.blobs[_BLOB_PATH]
    assert blob.data == data
    assert blob.content_type == "application/vnd.apache.parquet"


def test_upload_parquet_roundtrips_real_parquet_bytes() -> None:
    # Reuse the real-table fixtures from the earlier test blocks.
    table = events_to_arrow_table(
        [_EVENT_WITH_ORG, _EVENT_WITHOUT_ORG], _INGEST_RUN_ID, _INGESTED_AT
    )
    blob_bytes = table_to_parquet_bytes(table)

    client = _FakeClient()
    upload_parquet(client, _BUCKET, _BLOB_PATH, blob_bytes)
    stored = client.buckets[_BUCKET].blobs[_BLOB_PATH].data
    assert stored == blob_bytes  # bytes passed through unchanged.

    # And they still deserialize to the original table.
    assert stored is not None
    read_back = pq.read_table(pa.BufferReader(stored))
    assert read_back.equals(table)


def test_upload_parquet_overwrites_on_second_call() -> None:
    client = _FakeClient()
    upload_parquet(client, _BUCKET, _BLOB_PATH, b"first")
    upload_parquet(client, _BUCKET, _BLOB_PATH, b"second")
    bucket = client.buckets[_BUCKET]
    assert list(bucket.blobs.keys()) == [_BLOB_PATH]
    assert bucket.blobs[_BLOB_PATH].data == b"second"


def test_upload_parquet_propagates_gcs_errors() -> None:
    # A GoogleAPICallError-derived exception the client could raise.
    client = _FakeClient(raise_on_upload=ServiceUnavailable("simulated"))  # type: ignore[no-untyped-call]
    with pytest.raises(ServiceUnavailable):
        upload_parquet(client, _BUCKET, _BLOB_PATH, b"payload")


def test_upload_parquet_accepts_empty_data() -> None:
    client = _FakeClient()
    uri = upload_parquet(client, _BUCKET, _BLOB_PATH, b"")
    assert uri == f"gs://{_BUCKET}/{_BLOB_PATH}"
    assert client.buckets[_BUCKET].blobs[_BLOB_PATH].data == b""


# -----------------------------------------------------------------------------
# validate_batch — data_contract.md §3.3 (FM-06, FM-09, FM-12)
# -----------------------------------------------------------------------------

_EXPECTED_HOUR = datetime(2026, 10, 5, 14, tzinfo=UTC)


def _make_event(
    event_id: str,
    created_at: str = "2026-10-05T14:00:00Z",
    event_type: str = "WatchEvent",
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": event_id,
        "type": event_type,
        "actor": {"id": 42, "login": "octocat"},
        "repo": {"id": 7, "name": "octocat/hello-world"},
        "public": True,
        "created_at": created_at,
        "payload": payload if payload is not None else {"action": "started"},
    }


def _five_valid_events() -> list[dict[str, Any]]:
    # All inside hour 14 on 2026-10-05.
    return [
        _make_event("1001", "2026-10-05T14:00:00Z"),
        _make_event(
            "1002",
            "2026-10-05T14:15:00Z",
            event_type="IssuesEvent",
            payload={"action": "opened"},
        ),
        _make_event("1003", "2026-10-05T14:30:30Z"),
        _make_event(
            "1004",
            "2026-10-05T14:45:12Z",
            event_type="IssuesEvent",
            payload={"action": "closed"},
        ),
        _make_event("1005", "2026-10-05T14:59:59Z"),
    ]


def test_validate_batch_happy_path_returns_none() -> None:
    events = _five_valid_events()
    # Call without binding: mypy complains about asserting `is None` on a
    # typed `-> None`. Reaching the next line proves the call didn't raise.
    validate_batch(events, expected_hour=_EXPECTED_HOUR)


_REQUIRED_TOP_LEVEL_FIELDS = [
    "id",
    "type",
    "created_at",
    "actor",
    "repo",
    "public",
    "payload",
]


@pytest.mark.failure_mode("FM-06")
@pytest.mark.parametrize("field", _REQUIRED_TOP_LEVEL_FIELDS)
def test_validate_batch_missing_required_field_raises(field: str) -> None:
    events = _five_valid_events()
    # Drop `field` from one event (index 2) while keeping the others valid.
    events[2] = {k: v for k, v in events[2].items() if k != field}
    with pytest.raises(MissingRequiredFieldError):
        validate_batch(events, expected_hour=_EXPECTED_HOUR)


@pytest.mark.failure_mode("FM-09")
def test_validate_batch_one_event_out_of_hour_raises() -> None:
    events = _five_valid_events()
    # Shift one event to the next hour (one second past the boundary).
    events[3] = {**events[3], "created_at": "2026-10-05T15:00:01Z"}
    with pytest.raises(OutOfHourEventError):
        validate_batch(events, expected_hour=_EXPECTED_HOUR)


@pytest.mark.failure_mode("FM-09")
def test_validate_batch_all_in_hour_14_rejected_for_hour_15() -> None:
    events = _five_valid_events()
    expected = datetime(2026, 10, 5, 15, tzinfo=UTC)
    with pytest.raises(OutOfHourEventError):
        validate_batch(events, expected_hour=expected)


@pytest.mark.failure_mode("FM-12")
def test_validate_batch_empty_batch_raises_quality() -> None:
    with pytest.raises(BatchQualityError):
        validate_batch([], expected_hour=_EXPECTED_HOUR)


@pytest.mark.failure_mode("FM-12")
def test_validate_batch_too_many_rows_raises_quality() -> None:
    # 30,001 synthetic valid events: 4x the measured §3.2.1 upper
    # bound (7,736), so exceeds the docstring's 30,000-row ceiling by one.
    events = [_make_event(str(i)) for i in range(30_001)]
    with pytest.raises(BatchQualityError):
        validate_batch(events, expected_hour=_EXPECTED_HOUR)


@pytest.mark.failure_mode("FM-09")
@pytest.mark.failure_mode("FM-06")
def test_validate_batch_fm09_wins_over_fm06() -> None:
    # Precedence per data_contract.md §3.3: FM-09 > FM-06 > FM-12.
    # Build a batch with BOTH a missing-id event AND an out-of-hour event;
    # FM-09 must be the one raised.
    events = _five_valid_events()
    events[1] = {k: v for k, v in events[1].items() if k != "id"}  # FM-06
    events[3] = {**events[3], "created_at": "2026-10-05T15:00:01Z"}  # FM-09
    with pytest.raises(OutOfHourEventError):
        validate_batch(events, expected_hour=_EXPECTED_HOUR)


@pytest.mark.failure_mode("FM-06")
@pytest.mark.parametrize("path", ["actor.id", "repo.id"])
def test_validate_batch_detects_nested_required_null(path: str) -> None:
    # Nested REQUIREDs per data_contract.md §4.1: `actor.id` and `repo.id`.
    # A null child here would land as a null in a REQUIRED raw column
    # (FM-06); validate_batch must catch it instead of letting it slip
    # into pyarrow/BigQuery.
    parent, child = path.split(".")
    events = _five_valid_events()
    events[2] = {**events[2], parent: {**events[2][parent], child: None}}
    with pytest.raises(MissingRequiredFieldError, match=f"'?{path}'?"):
        validate_batch(events, expected_hour=_EXPECTED_HOUR)


# -----------------------------------------------------------------------------
# ingest_hour — orchestrator; data_contract.md §3.3 + §4.5 and
# architecture.md §4.2
# -----------------------------------------------------------------------------

import uuid  # noqa: E402

_HOUR_14 = "2026-10-05-14"
_URL_14 = "https://data.gharchive.org/2026-10-05-14.json.gz"


def _gzip_json_lines(objs: list[dict[str, Any]]) -> bytes:
    body = "\n".join(json.dumps(o) for o in objs)
    return gzip.compress(body.encode("utf-8"))


def _install_fake_fetch(
    monkeypatch: pytest.MonkeyPatch, fake: Any
) -> list[tuple[Any, ...]]:
    """Patch the s1 module's urlopen; return the call log."""
    calls: list[tuple[Any, ...]] = []

    def wrapper(url: Any, timeout: Any = None) -> Any:
        calls.append((url, timeout))
        return fake(url, timeout=timeout)

    monkeypatch.setattr(
        "osp_ingest.s1_gharchive_hour_to_gcs_parquet.urlopen",
        wrapper,
        raising=False,
    )
    return calls


def _three_valid_events_hour14() -> list[dict[str, Any]]:
    return [
        _make_event("2001", "2026-10-05T14:00:00Z"),
        _make_event(
            "2002",
            "2026-10-05T14:30:00Z",
            event_type="IssuesEvent",
            payload={"action": "opened"},
        ),
        _make_event("2003", "2026-10-05T14:59:00Z"),
    ]


# --- 1. Happy path ----------------------------------------------------------


def test_ingest_hour_happy_path(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = _three_valid_events_hour14()
    body = _gzip_json_lines(events)

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(body)

    _install_fake_fetch(monkeypatch, fake)

    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert isinstance(result, IngestResult)
    assert result.outcome == "success"
    assert result.failure_mode is None
    assert result.error_message is None
    assert result.hour == _HOUR_14
    assert result.expected_hour == datetime(2026, 10, 5, 14, tzinfo=UTC)
    assert result.trigger == "schedule"
    # UUID4
    parsed_uuid = uuid.UUID(result.ingest_run_id)
    assert parsed_uuid.version == 4
    # Timestamps
    assert result.started_at.tzinfo is not None
    assert result.finished_at.tzinfo is not None
    assert result.started_at <= result.finished_at
    # Counts
    assert result.bytes_downloaded == len(body)
    assert result.lines_read == 3
    assert result.parquet_rows == 3
    # URI + GCS capture
    expected_path = gcs_blob_path_for_hour(_HOUR_14)
    assert result.gcs_uri == f"gs://{_BUCKET}/{expected_path}"
    bucket = client.buckets[_BUCKET]
    blob = bucket.blobs[expected_path]
    assert blob.content_type == "application/vnd.apache.parquet"
    # End-to-end round-trip: the bytes on GCS match a table rebuilt from
    # the same parsed events with the same ingest_run_id / ingested_at.
    assert blob.data is not None
    read_back = pq.read_table(pa.BufferReader(blob.data))
    expected_table = events_to_arrow_table(
        events,
        ingest_run_id=result.ingest_run_id,
        ingested_at=result.started_at,
    )
    assert read_back.equals(expected_table)


# --- 2. FM-01 ---------------------------------------------------------------


@pytest.mark.failure_mode("FM-01")
def test_ingest_hour_fm01_missing(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        raise HTTPError(_URL_14, 404, "Not Found", {}, None)  # type: ignore[arg-type]

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "missing"
    assert result.failure_mode == "FM-01"
    assert result.gcs_uri is None
    assert result.bytes_downloaded is None
    assert result.lines_read is None
    assert result.parquet_rows is None
    assert result.error_message is not None
    assert "404" in result.error_message or _HOUR_14 in result.error_message
    assert client.buckets == {}


# --- 3. FM-03 ---------------------------------------------------------------


@pytest.mark.failure_mode("FM-03")
def test_ingest_hour_fm03_transient(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        raise URLError("dns fail")

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "failed"
    assert result.failure_mode == "FM-03"
    assert result.gcs_uri is None
    assert client.buckets == {}


# --- 4. FM-04 ---------------------------------------------------------------


@pytest.mark.failure_mode("FM-04")
def test_ingest_hour_fm04_truncated(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(b"hi", headers={"Content-Length": "100"})

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "failed"
    assert result.failure_mode == "FM-04"
    assert client.buckets == {}


# --- 5. FM-05 ---------------------------------------------------------------


@pytest.mark.failure_mode("FM-05")
def test_ingest_hour_fm05_empty(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(b"", headers={"Content-Length": "0"})

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "failed"
    assert result.failure_mode == "FM-05"
    assert client.buckets == {}


# --- 6. FM-06 ---------------------------------------------------------------


@pytest.mark.failure_mode("FM-06")
def test_ingest_hour_fm06_missing_field(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = _three_valid_events_hour14()
    events[1] = {k: v for k, v in events[1].items() if k != "id"}  # drop id
    body = _gzip_json_lines(events)

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(body)

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "failed"
    assert result.failure_mode == "FM-06"
    assert client.buckets == {}


# --- 7. FM-09 ---------------------------------------------------------------


@pytest.mark.failure_mode("FM-09")
def test_ingest_hour_fm09_out_of_hour(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = _three_valid_events_hour14()
    events[2] = {**events[2], "created_at": "2026-10-05T15:00:01Z"}
    body = _gzip_json_lines(events)

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(body)

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "failed"
    assert result.failure_mode == "FM-09"
    assert client.buckets == {}


# --- 8. FM-12 ---------------------------------------------------------------


@pytest.mark.failure_mode("FM-12")
def test_ingest_hour_fm12_empty_batch(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    body = gzip.compress(b"")

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(body)

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient()
    result = ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)

    assert result.outcome == "failed"
    assert result.failure_mode == "FM-12"
    assert client.buckets == {}


# --- 9. Unexpected exception propagates -------------------------------------


def test_ingest_hour_propagates_unexpected(
    monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = _three_valid_events_hour14()
    body = _gzip_json_lines(events)

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(body)

    _install_fake_fetch(monkeypatch, fake)
    client = _FakeClient(raise_on_upload=RuntimeError("boom"))
    with pytest.raises(RuntimeError, match="boom"):
        ingest_hour(_HOUR_14, gcs_client=client, bucket_name=_BUCKET)


# --- 10. trigger reflected on result ----------------------------------------


@pytest.mark.parametrize("trigger", ["backfill", "replay"])
def test_ingest_hour_trigger_reflected(
    trigger: str, monkeypatch: pytest.MonkeyPatch, no_sleep: None
) -> None:
    events = _three_valid_events_hour14()
    body = _gzip_json_lines(events)

    def fake(url: Any, timeout: Any = None) -> _FakeResponse:
        return _FakeResponse(body)

    _install_fake_fetch(monkeypatch, fake)
    result = ingest_hour(
        _HOUR_14,
        gcs_client=_FakeClient(),
        bucket_name=_BUCKET,
        trigger=trigger,  # type: ignore[arg-type]
    )
    assert result.trigger == trigger
