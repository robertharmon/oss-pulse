"""Stage 1 — Fetch one GH Archive hour, validate it, write Zstandard Parquet to GCS.

Reads:  https://data.gharchive.org/<YYYY-MM-DD-H>.json.gz (unpadded hour).
Writes: gs://osp-raw-events-<env>/gharchive/year=YYYY/month=MM/day=DD/hour=HH.parquet

Spec: docs/data_contract.md §3 (upstream) and §4.1 (raw schema). The fetch,
Great Expectations validation, and Parquet write steps land in later PRs
under roadmap M3.
"""

import gzip
import json
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import google.cloud.storage as storage
import great_expectations as gx
import pandas as pd

# pyarrow ships no py.typed marker; stubs live in a separate third-party
# package we chose not to add.
import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

_PROJECT_HOUR = re.compile(r"(\d{4}-\d{2}-\d{2})-(\d{2})")

# GH Archive 403s urllib's default UA; we identify ourselves honestly
# instead of spoofing a browser.
_USER_AGENT = "oss-pulse/1.0 (+https://github.com/robertharmon/oss-pulse)"

# BigQuery TIMESTAMP columns are UTC with microsecond precision.
_UTC_US = pa.timestamp("us", tz="UTC")


# RAW_SCHEMA is the BigQuery-facing schema for raw_gharchive_events
# (data_contract.md §4.1). REQUIRED (``nullable=False``) matches the
# contract's non-nullable columns; the load job rejects nulls there
# (DECISIONS §6, fail-fast). ``payload`` is contract type JSON but pyarrow
# has no first-class JSON dtype; we use STRING, which BigQuery's Parquet
# loader accepts into a JSON destination column.
RAW_SCHEMA: pa.Schema = pa.schema(
    [
        pa.field("event_id", pa.string(), nullable=False),
        pa.field("event_type", pa.string(), nullable=False),
        pa.field("actor_id", pa.int64(), nullable=False),
        pa.field("actor_login", pa.string(), nullable=True),
        pa.field("repo_id", pa.int64(), nullable=False),
        pa.field("repo_name", pa.string(), nullable=True),
        pa.field("org_id", pa.int64(), nullable=True),
        pa.field("org_login", pa.string(), nullable=True),
        pa.field("is_public", pa.bool_(), nullable=False),
        pa.field("payload", pa.string(), nullable=True),
        pa.field("created_at", _UTC_US, nullable=False),
        pa.field("event_hour", _UTC_US, nullable=False),
        pa.field("ingest_run_id", pa.string(), nullable=False),
        pa.field("ingested_at", _UTC_US, nullable=False),
    ]
)


def gharchive_hour_url(hour: str) -> str:
    """Return GH Archive's URL for a project hour string like ``2026-11-10-05``.

    The project writes hours zero-padded; GH Archive's URLs use the unpadded
    hour (data contract §3.1), so ``-05`` becomes ``-5``.
    """
    match = _PROJECT_HOUR.fullmatch(hour)
    if match is None or int(match.group(2)) > 23:
        raise ValueError(f"not a YYYY-MM-DD-HH hour: {hour!r}")
    return f"https://data.gharchive.org/{match.group(1)}-{int(match.group(2))}.json.gz"


def parse_ndjson_gz(data: bytes) -> list[dict[str, Any]]:
    """Decompress gzipped line-delimited JSON and return one dict per event.

    Each line of the decompressed body is one GH Archive event
    (data_contract.md §3.1). No transformation: returned dicts carry
    whatever keys GH Archive sent, verbatim. Shape-checking happens later,
    in the Great Expectations suite (FM-06, FM-09, FM-12).

    Raises on non-gzip input (``gzip.BadGzipFile``), invalid UTF-8
    (``UnicodeDecodeError``), malformed JSON (``json.JSONDecodeError``), or
    a line that decodes to a non-object (``ValueError``). Fail-fast,
    DECISIONS §6.
    """
    text = gzip.decompress(data).decode("utf-8")
    events: list[dict[str, Any]] = []
    # Split on \n only. str.splitlines() also splits on other Unicode line
    # boundaries (LINE SEPARATOR U+2028, PARAGRAPH SEPARATOR U+2029, NEL
    # U+0085, \v, \f, \x1c..\x1e) which are legal inside JSON strings — GH
    # Archive events routinely carry them in commit messages, issue titles
    # and PR descriptions. NDJSON is \n-delimited (module docstring), so
    # split("\n") is the correct scan.
    for line in text.split("\n"):
        if not line:
            continue
        parsed = json.loads(line)
        if not isinstance(parsed, dict):
            raise ValueError(
                f"expected a JSON object per line, got {type(parsed).__name__}"
            )
        events.append(parsed)
    return events


def events_to_arrow_table(
    events: list[dict[str, Any]],
    ingest_run_id: str,
    ingested_at: datetime,
) -> pa.Table:
    """Turn parsed GH Archive events into a ``pa.Table`` matching ``RAW_SCHEMA``.

    Flattens GH Archive's nested shape (``actor.id``, ``repo.name``,
    ``org.id``, ``org.login``) into the 14 contract columns; derives
    ``event_hour`` as ``created_at`` truncated to the hour; serializes
    ``payload`` to a JSON string so it maps onto the contract's JSON
    column via ``pa.string()``; and stamps every row with the given
    ``ingest_run_id`` and ``ingested_at``.

    Spec: docs/data_contract.md §4.1 (columns, types, nullability) and
    §3.1 (``created_at`` is UTC, GH Archive ``Z``-suffixed).

    Raises:
        ``KeyError`` — a required field (``id``, ``type``, ``actor.id``,
        ``repo.id``, ``public``, ``created_at``, ``payload``) is missing.
        This is FM-06 at the Python layer; the Great Expectations suite
        and the ``REQUIRED`` schema on load are the other two backstops.
    """
    rows: list[dict[str, Any]] = []
    for event in events:
        created_at = datetime.fromisoformat(event["created_at"])
        event_hour = created_at.replace(minute=0, second=0, microsecond=0)
        actor = event["actor"]
        repo = event["repo"]
        org = event.get("org") or {}
        rows.append(
            {
                "event_id": event["id"],
                "event_type": event["type"],
                "actor_id": actor["id"],
                "actor_login": actor.get("login"),
                "repo_id": repo["id"],
                "repo_name": repo.get("name"),
                "org_id": org.get("id"),
                "org_login": org.get("login"),
                "is_public": event["public"],
                "payload": json.dumps(event["payload"]),
                "created_at": created_at,
                "event_hour": event_hour,
                "ingest_run_id": ingest_run_id,
                "ingested_at": ingested_at,
            }
        )
    return pa.Table.from_pylist(rows, schema=RAW_SCHEMA)


def gcs_blob_path_for_hour(hour: str) -> str:
    """Return the GCS blob path for one GH Archive hour's Parquet file.

    ``"2026-10-05-14"`` becomes
    ``"gharchive/year=2026/month=10/day=05/hour=14.parquet"`` — Hive-style
    partition key/value pairs, zero-padded (architecture.md §2 diagram
    and the module header's ``Writes:`` line). Same ``YYYY-MM-DD-HH``
    hour grammar as ``gharchive_hour_url``.
    """
    match = _PROJECT_HOUR.fullmatch(hour)
    if match is None or int(match.group(2)) > 23:
        raise ValueError(f"not a YYYY-MM-DD-HH hour: {hour!r}")
    yyyy, mm, dd = match.group(1).split("-")
    hh = match.group(2)
    return f"gharchive/year={yyyy}/month={mm}/day={dd}/hour={hh}.parquet"


def table_to_parquet_bytes(table: pa.Table) -> bytes:
    """Serialize ``table`` to Zstandard-compressed Parquet as bytes.

    Zstandard per the roadmap M3 bullet ("Parquet is Zstandard"). Returns
    bytes rather than writing to a path so the GCS upload step (next PR)
    can pass them straight to a blob and tests can round-trip without
    touching disk.
    """
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue().to_pybytes()  # type: ignore[no-any-return]


class IngestError(Exception):
    """Base for ingest-layer failures that map to data-contract failure modes."""


class MissingHourError(IngestError):
    """GH Archive returned 404 for the requested hour (FM-01)."""


class TransientFetchError(IngestError):
    """HTTP 5xx, timeout or network error on the GET, after retries (FM-03)."""


class TruncatedDownloadError(IngestError):
    """Bytes received did not match ``Content-Length``, after retries (FM-04)."""


class EmptyFileError(IngestError):
    """GH Archive returned a zero-byte body (FM-05)."""


def fetch_hour(
    hour: str,
    *,
    timeout: float = 30.0,
    max_retries: int = 3,
) -> bytes:
    """Fetch one GH Archive hour's gzipped bytes.

    Builds the URL with ``gharchive_hour_url`` and issues a single
    blocking GET per attempt.

    Spec: docs/data_contract.md §3.3 (FM-01/03/04/05 and the 3-attempt
    in-run retry rule for transient failures).

    Raises:
        ``ValueError`` — ``hour`` doesn't match the project's
        ``YYYY-MM-DD-HH`` grammar (same shape as ``gharchive_hour_url``).
        ``MissingHourError`` — HTTP 404 (FM-01); not retried, since a 404
        means the hour isn't published, and scheduled runs retry it.
        ``TransientFetchError`` — 5xx, timeout, or network error on every
        attempt, up to ``max_retries`` (FM-03). An unexpected non-404 4xx
        also surfaces here on the first attempt.
        ``TruncatedDownloadError`` — bytes received ≠ ``Content-Length``
        on every attempt (FM-04; contract §3.3 says FM-04 is treated as
        FM-03, i.e. retried in-run).
        ``EmptyFileError`` — the response body has length zero (FM-05);
        not retried.
    """
    url = gharchive_hour_url(hour)
    last_err: Exception | None = None
    last_was_truncation = False
    request = Request(url, headers={"User-Agent": _USER_AGENT})  # noqa: S310 - fixed HTTPS URL
    for attempt in range(1, max_retries + 1):
        try:
            with urlopen(request, timeout=timeout) as resp:  # noqa: S310 - fixed HTTPS URL
                body: bytes = resp.read()
            if len(body) == 0:
                raise EmptyFileError(f"GH Archive returned a zero-byte body for {hour}")
            expected = resp.headers.get("Content-Length")
            if expected is not None and len(body) != int(expected):
                last_was_truncation = True
                last_err = None
            else:
                return body
        except HTTPError as exc:
            if exc.code == 404:
                raise MissingHourError(f"GH Archive 404 for {hour} at {url}") from exc
            if not (500 <= exc.code < 600):
                # Unexpected non-404 4xx (e.g. 403, 410, 418). Surfaces on
                # the first attempt since retrying client-side errors can't
                # help; keeping it in TransientFetchError for now because a
                # dedicated class would be premature until we see one in
                # the wild (contract §3.3 only names 5xx explicitly).
                raise TransientFetchError(
                    f"GH Archive {exc.code} for {hour} at {url}"
                ) from exc
            last_err = exc
            last_was_truncation = False
        except (URLError, TimeoutError, OSError) as exc:
            last_err = exc
            last_was_truncation = False
        if attempt < max_retries:
            time.sleep(2 ** (attempt - 1))
    if last_was_truncation:
        raise TruncatedDownloadError(
            f"truncated download for {hour} after {max_retries} attempts"
        )
    raise TransientFetchError(
        f"GH Archive failing after {max_retries} attempts for {hour}"
    ) from last_err


_PARQUET_CONTENT_TYPE = "application/vnd.apache.parquet"


def upload_parquet(
    client: storage.Client,
    bucket_name: str,
    blob_path: str,
    data: bytes,
) -> str:
    """Upload ``data`` to ``gs://{bucket_name}/{blob_path}`` and return its URI.

    The caller owns ``client``'s lifetime (DECISIONS §7); this function
    neither constructs nor closes it. ``google.cloud.storage.Client``
    does not implement the context-manager protocol and has no
    ``close`` — the SDK's requests Session is garbage-collected when
    the client reference drops. Content-Type is set to
    ``application/vnd.apache.parquet`` so GCS object listings identify
    the blob honestly.

    Spec: docs/architecture.md §2 (GCS layout) and docs/access_matrix.md
    §4 (ingest's ``storage.objectUser`` grant on ``osp-raw-events-<env>``
    allows this create/overwrite).

    Fails fast on any GCS error (DECISIONS §6): the client's exceptions
    propagate as-is. The orchestrator decides whether a given failure is
    retryable.
    """
    blob = client.bucket(bucket_name).blob(blob_path)
    blob.upload_from_string(data, content_type=_PARQUET_CONTENT_TYPE)
    return f"gs://{bucket_name}/{blob_path}"


_REQUIRED_FIELDS = ("id", "type", "created_at", "actor", "repo", "public", "payload")
# Nested paths (``parent.child``) that are REQUIRED per data_contract.md
# §4.1. The parent dict is covered by ``_REQUIRED_FIELDS``'s top-level
# not-null check; here we also assert the child is non-null. GE doesn't
# have a first-class nested-null expectation, so this runs in Python
# after the top-level sweep.
_NESTED_REQUIRED_PATHS = ("actor.id", "repo.id")
_MAX_BATCH_ROWS = 30_000


class BatchValidationError(IngestError):
    """Great Expectations rejected the fetched batch (FM-06/09/12)."""


class MissingRequiredFieldError(BatchValidationError):
    """A record lacks a required top-level field (FM-06)."""


class OutOfHourEventError(BatchValidationError):
    """One or more events' ``created_at`` falls outside the file's hour (FM-09)."""


class BatchQualityError(BatchValidationError):
    """Row-count range or other quality expectation failed (FM-12)."""


def validate_batch(
    events: list[dict[str, Any]],
    *,
    expected_hour: datetime,
) -> None:
    """Run the Great Expectations suite over ``events`` for ``expected_hour``.

    Returns ``None`` on success; raises on the first failing expectation,
    mapping each expectation to its failure-mode ID so the audit-row
    writer can later record the right FM-nn (DECISIONS §6 fail-fast).

    Spec: docs/data_contract.md §3.3 FM-06/09/12 and §4.1 required-field
    list; the row-count range tracks the measured 5,171-7,736 band
    (§3.2.1) with a 4x upper bound so a growth day doesn't false-alarm.

    Raises:
        ``MissingRequiredFieldError`` — one of ``id``, ``type``,
        ``created_at``, ``actor``, ``repo``, ``public`` or ``payload`` is
        missing from some event (FM-06; also caught at the Python layer
        by ``events_to_arrow_table`` and at the BigQuery layer by the
        REQUIRED schema — this is defense in depth).
        ``OutOfHourEventError`` — an event's ``created_at``, truncated to
        the hour, differs from ``expected_hour`` (FM-09).
        ``BatchQualityError`` — fewer than 1 or more than 30,000 rows
        (FM-12).
    """
    if not events:
        raise BatchQualityError(
            f"empty batch (expected 1..{_MAX_BATCH_ROWS} events, got 0)"
        )

    df = pd.DataFrame(events)

    # FM-09 first per data_contract.md §3.3 precedence. Only rows with a
    # non-null created_at are checked here; missing created_at is FM-06.
    if "created_at" in df.columns:
        expected_ts = pd.Timestamp(expected_hour).tz_convert("UTC")
        has_ca = df["created_at"].notna()
        if has_ca.any():
            parsed = pd.to_datetime(
                df.loc[has_ca, "created_at"], utc=True, errors="coerce"
            )
            hours = parsed.dt.floor("h")
            off_hour = df.loc[has_ca][hours != expected_ts]
            if len(off_hour) > 0:
                raise OutOfHourEventError(
                    f"{len(off_hour)} event(s) outside expected_hour "
                    f"{expected_ts.isoformat()}"
                )

    # Build the GE batch once; FM-06 and FM-12 both validate against it.
    context = gx.get_context(mode="ephemeral")
    data_source = context.data_sources.add_pandas("batch_source")
    asset = data_source.add_dataframe_asset(name="events")
    batch_definition = asset.add_batch_definition_whole_dataframe(name="batch")
    batch = batch_definition.get_batch(batch_parameters={"dataframe": df})

    # FM-06: required top-level fields present and non-null.
    for field in _REQUIRED_FIELDS:
        if field not in df.columns:
            raise MissingRequiredFieldError(
                f"missing required top-level field: {field!r}"
            )
        result = batch.validate(
            gx.expectations.ExpectColumnValuesToNotBeNull(column=field)  # type: ignore[attr-defined]
        )
        if not result.success:
            raise MissingRequiredFieldError(
                f"required field {field!r} is null in some event"
            )

    # FM-06 (nested): REQUIRED sub-fields inside otherwise-present parent
    # dicts. GE's not-null expectation operates per column; nested keys
    # need a Python pass over the parent column's values.
    for path in _NESTED_REQUIRED_PATHS:
        parent, child = path.split(".")
        for value in df[parent]:
            if isinstance(value, dict) and value.get(child) is None:
                raise MissingRequiredFieldError(
                    f"required nested field {path!r} is null in some event"
                )

    # FM-12: row-count range.
    result = batch.validate(
        gx.expectations.ExpectTableRowCountToBeBetween(  # type: ignore[attr-defined]
            min_value=1, max_value=_MAX_BATCH_ROWS
        )
    )
    if not result.success:
        raise BatchQualityError(
            f"batch row count {len(df)} out of range 1..{_MAX_BATCH_ROWS}"
        )


Trigger = Literal["schedule", "replay", "backfill"]
Outcome = Literal["success", "missing", "failed"]


@dataclass(frozen=True)
class IngestResult:
    """One attempt's outcome. Shape matches ``raw_ingest_audit`` columns
    (data_contract.md §4.5), minus ``http_status``, ``bq_load_job_id`` and
    ``attempt_number`` which the BQ audit-row writer and the hour-loop
    retry layer own (both land in later PRs).
    """

    hour: str
    expected_hour: datetime
    ingest_run_id: str
    trigger: Trigger
    started_at: datetime
    finished_at: datetime
    outcome: Outcome
    failure_mode: str | None
    bytes_downloaded: int | None
    lines_read: int | None
    parquet_rows: int | None
    gcs_uri: str | None
    error_message: str | None


def ingest_hour(
    hour: str,
    *,
    gcs_client: storage.Client,
    bucket_name: str,
    trigger: Trigger = "schedule",
) -> IngestResult:
    """Run one hour's ingest attempt end-to-end.

    Chains ``fetch_hour`` → ``parse_ndjson_gz`` → ``validate_batch`` →
    ``events_to_arrow_table`` → ``table_to_parquet_bytes`` →
    ``upload_parquet``. Generates ``ingest_run_id`` (UUID4) and the
    ``started_at`` / ``finished_at`` UTC timestamps itself; the caller
    owns the ``storage.Client`` lifetime (DECISIONS §7). The GCS SDK's
    ``Client`` is not a context manager and has no ``close`` — the
    underlying requests Session is GC-cleaned when the reference drops.

    Spec: docs/data_contract.md §3.3 (failure modes) and §4.5
    (``raw_ingest_audit`` columns); docs/architecture.md §4.2 (trace
    through ingest).

    Catches every ``IngestError`` subclass and maps it to the right
    ``failure_mode`` ID on the returned ``IngestResult`` — the audit-row
    writer (next PR) persists the result verbatim, so the mapping lives
    here, not there. Unexpected exceptions (programmer errors, OOM,
    SIGTERM) propagate; contract §3.3 maps those to FM-18 at the Cloud
    Run crash-log layer.

    Returns:
        ``IngestResult`` with ``outcome="success"`` and every metric
        populated when the hour lands, ``outcome="missing"`` on FM-01
        (404), or ``outcome="failed"`` with the right ``failure_mode``
        ID on any other ``IngestError``.
    """
    ingest_run_id = str(uuid.uuid4())
    started_at = datetime.now(UTC)
    match = _PROJECT_HOUR.fullmatch(hour)
    if match is None or int(match.group(2)) > 23:
        raise ValueError(f"not a YYYY-MM-DD-HH hour: {hour!r}")
    yyyy, mm, dd = match.group(1).split("-")
    expected_hour = datetime(
        int(yyyy), int(mm), int(dd), int(match.group(2)), tzinfo=UTC
    )

    def _result(
        outcome: Outcome,
        *,
        failure_mode: str | None = None,
        bytes_downloaded: int | None = None,
        lines_read: int | None = None,
        parquet_rows: int | None = None,
        gcs_uri: str | None = None,
        error_message: str | None = None,
    ) -> IngestResult:
        return IngestResult(
            hour=hour,
            expected_hour=expected_hour,
            ingest_run_id=ingest_run_id,
            trigger=trigger,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            outcome=outcome,
            failure_mode=failure_mode,
            bytes_downloaded=bytes_downloaded,
            lines_read=lines_read,
            parquet_rows=parquet_rows,
            gcs_uri=gcs_uri,
            error_message=error_message,
        )

    try:
        body = fetch_hour(hour)
        events = parse_ndjson_gz(body)
        validate_batch(events, expected_hour=expected_hour)
        table = events_to_arrow_table(
            events, ingest_run_id=ingest_run_id, ingested_at=started_at
        )
        parquet_bytes = table_to_parquet_bytes(table)
        blob_path = gcs_blob_path_for_hour(hour)
        gcs_uri = upload_parquet(gcs_client, bucket_name, blob_path, parquet_bytes)
    except MissingHourError as exc:
        return _result("missing", failure_mode="FM-01", error_message=str(exc))
    except IngestError as exc:
        return _result(
            "failed",
            failure_mode=_FAILURE_MODE_BY_EXCEPTION.get(type(exc), "FM-18"),
            error_message=str(exc),
        )

    return _result(
        "success",
        bytes_downloaded=len(body),
        lines_read=len(events),
        parquet_rows=table.num_rows,
        gcs_uri=gcs_uri,
    )


_FAILURE_MODE_BY_EXCEPTION: dict[type[IngestError], str] = {
    MissingHourError: "FM-01",
    TransientFetchError: "FM-03",
    TruncatedDownloadError: "FM-04",
    EmptyFileError: "FM-05",
    MissingRequiredFieldError: "FM-06",
    OutOfHourEventError: "FM-09",
    BatchQualityError: "FM-12",
}
