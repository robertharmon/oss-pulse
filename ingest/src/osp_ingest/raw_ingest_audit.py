"""The `raw_ingest_audit` table: schema, row builder, attempt counter, log rule.

Writes: one row per ingest attempt into
`osp_raw_<env>.raw_ingest_audit` (data_contract.md §4.5).

The row is written at the end of each attempt with a BigQuery **load
job** (append, never DML — cost_model.md §4.4). This module owns the
pure logic — schema, row construction, attempt counting, and the
WARNING/WARNING/ERROR log rule from RUNBOOK §3.2 — so the BQ load-job
wrapper in a later PR stays a thin adapter over `tabledata.list` and
`load_table_from_json`.

Spec:
- data_contract.md §3.3 (retry/alert rule; FM-01/03/04/05 availability
  failures retry, FM-06/09/12 content failures don't)
- data_contract.md §4.5 (table columns, grain, load-job-only rule)
- RUNBOOK §3.2 (missing-hour routing: attempts 1-2 WARNING, 3 ERROR)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

# pyarrow ships no py.typed marker; stubs live in a separate third-party
# package we chose not to add.
import pyarrow as pa  # type: ignore[import-untyped]

from osp_ingest.s1_gharchive_hour_to_gcs_parquet import (
    IngestResult,
    Outcome,
    Trigger,
)

# BigQuery TIMESTAMP columns are UTC with microsecond precision — same
# choice as RAW_SCHEMA in s1.
_UTC_US = pa.timestamp("us", tz="UTC")


# AUDIT_SCHEMA is the BigQuery-facing schema for raw_ingest_audit
# (data_contract.md §4.5). REQUIRED (``nullable=False``) matches the
# contract's non-nullable columns; the load job rejects nulls there.
AUDIT_SCHEMA: pa.Schema = pa.schema(
    [
        pa.field("ingest_run_id", pa.string(), nullable=False),
        pa.field("event_hour", _UTC_US, nullable=False),
        pa.field("trigger", pa.string(), nullable=False),
        pa.field("attempt_number", pa.int64(), nullable=False),
        pa.field("started_at", _UTC_US, nullable=False),
        pa.field("finished_at", _UTC_US, nullable=False),
        pa.field("outcome", pa.string(), nullable=False),
        pa.field("failure_mode", pa.string(), nullable=True),
        pa.field("http_status", pa.int64(), nullable=True),
        pa.field("bytes_downloaded", pa.int64(), nullable=True),
        pa.field("lines_read", pa.int64(), nullable=True),
        pa.field("parquet_rows", pa.int64(), nullable=True),
        pa.field("rows_loaded", pa.int64(), nullable=True),
        pa.field("gcs_uri", pa.string(), nullable=True),
        pa.field("bq_load_job_id", pa.string(), nullable=True),
        pa.field("error_message", pa.string(), nullable=True),
    ]
)


# Failure modes whose scheduled retries are part of normal operation
# (data_contract.md §3.3). First and second occurrence log WARNING, the
# third ERROR. Content failures (FM-06/09/12) and pipeline failures are
# not on this list — they log ERROR on the first attempt.
AVAILABILITY_FAILURE_MODES: frozenset[str] = frozenset(
    {"FM-01", "FM-03", "FM-04", "FM-05"}
)


@dataclass(frozen=True)
class AuditRow:
    """One row of ``raw_ingest_audit`` (data_contract.md §4.5).

    Field order and types match ``AUDIT_SCHEMA``. ``trigger`` and
    ``outcome`` reuse the ``Trigger`` / ``Outcome`` ``Literal`` types from
    s1, so a row can't be constructed with a value the staging layer's
    ``accepted_values`` test would reject.
    """

    ingest_run_id: str
    event_hour: datetime
    trigger: Trigger
    attempt_number: int
    started_at: datetime
    finished_at: datetime
    outcome: Outcome
    failure_mode: str | None
    http_status: int | None
    bytes_downloaded: int | None
    lines_read: int | None
    parquet_rows: int | None
    rows_loaded: int | None
    gcs_uri: str | None
    bq_load_job_id: str | None
    error_message: str | None


# Credential-shaped substrings that must never land in the audit row's
# `error_message` column (data_contract.md §4.5 — "Never contains
# credentials"). Order matters: PEM blocks and JSON `private_key` fields
# are redacted field-value-preserving so surrounding context survives
# for debugging; the rest replace the whole match.
_REDACTION_TOKEN = "<REDACTED>"  # noqa: S105 - literal placeholder, not a secret
_CREDENTIAL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # PEM private key blocks — DOTALL so a block spanning newlines matches
    # as one span. Replaced whole-block, surrounding prose survives.
    (
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        _REDACTION_TOKEN,
    ),
    # JSON `"private_key": "..."` field. Keep the field name so the
    # redacted output is still identifiable as a service-account JSON.
    (
        re.compile(r'"private_key"\s*:\s*"[^"]*"'),
        f'"private_key": "{_REDACTION_TOKEN}"',
    ),
    # Bearer tokens in HTTP auth headers surfaced in error strings.
    (
        re.compile(r"Bearer\s+[A-Za-z0-9._\-~+/=]{10,}"),
        _REDACTION_TOKEN,
    ),
    # GCP OAuth access tokens.
    (
        re.compile(r"ya29\.[A-Za-z0-9_\-]+"),
        _REDACTION_TOKEN,
    ),
    # Google API keys.
    (
        re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
        _REDACTION_TOKEN,
    ),
    # URL query parameters that carry credentials. Preserve the key
    # name so the redacted output still reads as a URL.
    (
        re.compile(
            r"(?i)\b(access_token|token|password|secret|api[_-]?key)=[^&\s\"']+",
        ),
        rf"\1={_REDACTION_TOKEN}",
    ),
)

# `error_message` column cap per data_contract.md §4.5 ("First 1,000
# characters"). Truncate AFTER redaction so a credential straddling the
# 1,000-char boundary can't leak through.
_ERROR_MESSAGE_MAX_CHARS = 1000


def _redact_credentials(s: str) -> str:
    """Replace credential-shaped substrings in ``s`` with ``<REDACTED>``.

    Idempotent — the token itself matches no pattern. Called on non-
    ``None`` strings only; the caller gates on ``None``.
    """
    for pattern, replacement in _CREDENTIAL_PATTERNS:
        s = pattern.sub(replacement, s)
    return s


def _sanitize_error_message(error_message: str | None) -> str | None:
    """Prepare ``error_message`` for the audit row.

    Redact credentials first, then truncate to 1,000 chars. ``None``
    passes through unchanged.
    """
    if error_message is None:
        return None
    return _redact_credentials(error_message)[:_ERROR_MESSAGE_MAX_CHARS]


def build_audit_row(
    result: IngestResult,
    *,
    attempt_number: int,
    rows_loaded: int | None = None,
    http_status: int | None = None,
    bq_load_job_id: str | None = None,
) -> AuditRow:
    """Turn an ``IngestResult`` plus load-job metadata into an ``AuditRow``.

    ``IngestResult`` (s1) carries what one attempt observed end-to-end;
    ``rows_loaded`` and ``bq_load_job_id`` come from the BigQuery load
    job's statistics (``cost_model.md`` §4.4 — load jobs are free, their
    ``output_rows`` is the authoritative row count). ``http_status`` is
    the last response code ingest saw from GH Archive; ``attempt_number``
    is computed by ``compute_attempt_number`` from prior audit rows.

    ``error_message`` is credential-redacted then capped at 1,000
    characters per data_contract.md §4.5. Redaction runs first so a
    credential straddling the 1,000-char cut can't leak through.

    Spec: data_contract.md §4.5 (column semantics).
    """
    return AuditRow(
        ingest_run_id=result.ingest_run_id,
        event_hour=result.expected_hour,
        trigger=result.trigger,
        attempt_number=attempt_number,
        started_at=result.started_at,
        finished_at=result.finished_at,
        outcome=result.outcome,
        failure_mode=result.failure_mode,
        http_status=http_status,
        bytes_downloaded=result.bytes_downloaded,
        lines_read=result.lines_read,
        parquet_rows=result.parquet_rows,
        rows_loaded=rows_loaded,
        gcs_uri=result.gcs_uri,
        bq_load_job_id=bq_load_job_id,
        error_message=_sanitize_error_message(result.error_message),
    )


def compute_attempt_number(
    prior_attempts: list[AuditRow],
    *,
    trigger: Trigger,
) -> int:
    """Count a ``schedule`` attempt as 1 + failed schedule attempts since last success.

    For ``replay`` and ``backfill``, always returns 1 (data_contract.md
    §4.5: "1 for replay and backfill"). The caller fetches prior attempts
    for the hour via ``tabledata.list`` (free) in a later PR; this
    function stays pure so the retry/alert rule from §3.3 is unit-testable
    without BigQuery.

    ``prior_attempts`` is the list of prior attempts for the same
    ``event_hour``, in any order. Only ``schedule``-triggered failures
    since the hour's last success count toward the number — a prior
    ``replay`` or ``backfill`` attempt neither resets nor advances the
    schedule attempt count (§3.3 "retry rule" names scheduled attempts
    specifically).

    Returns 1, 2, 3, or higher. The caller stops scheduled retries after
    the 3rd failed attempt (§3.3); this function reports the count
    truthfully regardless.
    """
    if trigger != "schedule":
        return 1
    ordered = sorted(prior_attempts, key=lambda r: r.started_at)
    failures_since_success = 0
    for row in ordered:
        if row.trigger != "schedule":
            continue
        if row.outcome == "success":
            failures_since_success = 0
        else:
            failures_since_success += 1
    return failures_since_success + 1


def log_outcome(row: AuditRow, logger: logging.Logger) -> None:
    """Emit the log record for one audit row per RUNBOOK §3.2.

    - ``outcome == "success"`` → ``INFO`` (the normal case).
    - ``outcome`` in ``{"missing", "failed"}`` **and** the row's
      ``failure_mode`` is an availability mode (``AVAILABILITY_FAILURE_MODES``)
      **and** ``trigger == "schedule"``: attempt 1 and 2 → ``WARNING``
      (don't page, GH Archive may still publish), attempt 3+ → ``ERROR``
      (alert; scheduled retries stop, author replays by hand).
    - Any other failure (content failure, pipeline failure, or any
      failure on a ``replay`` / ``backfill`` trigger) → ``ERROR`` on
      the first attempt.

    The log message carries ``hour``, ``trigger``, ``attempt_number``,
    ``outcome``, ``failure_mode`` and ``ingest_run_id`` as structured
    ``extra`` fields, so Cloud Logging's log-based alert policy can
    filter by them without parsing the text.
    """
    if row.outcome == "success":
        level = logging.INFO
    elif (
        row.trigger == "schedule"
        and row.failure_mode in AVAILABILITY_FAILURE_MODES
        and row.attempt_number <= 2
    ):
        level = logging.WARNING
    else:
        level = logging.ERROR
    logger.log(
        level,
        "ingest %s: %s (attempt %d, %s)",
        row.outcome,
        row.failure_mode or "ok",
        row.attempt_number,
        row.trigger,
        extra={
            "hour": row.event_hour,
            "trigger": row.trigger,
            "attempt_number": row.attempt_number,
            "outcome": row.outcome,
            "failure_mode": row.failure_mode,
            "ingest_run_id": row.ingest_run_id,
        },
    )


class AuditBQClient(Protocol):
    """The two BigQuery operations the audit writer needs. Implementations:
    the real ``google.cloud.bigquery.Client``-backed adapter, plus the
    in-test fake.

    Separate from s2's ``BQClient`` seam (``s2_gharchive_gcs_parquet_to_bq_raw``):
    s2 loads one hour's Parquet, the audit writer appends one row and
    reads the hour's prior attempts. Two Protocols keep each caller's
    dependency surface minimal.
    """

    def fetch_prior_attempts(
        self, *, table_fqn: str, event_hour: datetime
    ) -> list[AuditRow]:
        """Return every ``raw_ingest_audit`` row for ``event_hour``.

        Order is not guaranteed; ``compute_attempt_number`` sorts by
        ``started_at``. Reads via ``tabledata.list`` (free, data_contract
        §4.5), not a query — the audit table is tiny by design (~730
        rows/month in prod, tables.tf `raw_ingest_audit` comment).
        """
        ...

    def append_audit_row(
        self, *, table_fqn: str, row: AuditRow, labels: dict[str, str]
    ) -> None:
        """Append one ``AuditRow`` via a BigQuery load job.

        Load jobs only — never DML (cost_model §4.4). ``labels`` includes
        ``component`` per cost_model §10. The job blocks on
        ``job.result()`` so a failure to write the audit row raises
        (DECISIONS §6).
        """
        ...
