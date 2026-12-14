"""Red tests for the audit side of ``BigQueryAdapter``.

Covers the two ``AuditBQClient`` Protocol methods implemented on
``BigQueryAdapter``:

- ``fetch_prior_attempts`` — read all ``raw_ingest_audit`` rows for a
  given ``event_hour`` via ``client.list_rows`` (``tabledata.list``,
  free per data_contract.md §4.5).
- ``append_audit_row`` — append one ``AuditRow`` via a BigQuery
  **load job** (``load_table_from_json``, ``WRITE_APPEND``, explicit
  schema), never DML (data_contract.md §4.5, cost_model.md §4.4).

Pattern mirrors ``tests/ingest/test_bq_adapter.py``: hand-rolled
``@dataclass`` fakes that record calls in lists. No ``unittest.mock``.
The fake stands in for ``google.cloud.bigquery.Client`` and is passed
into ``BigQueryAdapter``.

Spec sources:
- data_contract.md §4.5 — ``raw_ingest_audit`` columns, grain,
  load-jobs-only rule, ``tabledata.list`` reads.
- data_contract.md §3.3 — retry/alert rule (prior attempts fetched to
  compute attempt_number).
- cost_model.md §10 — ``component`` label on every billable operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

from google.cloud import bigquery

from osp_ingest.bq_adapter import BigQueryAdapter
from osp_ingest.raw_ingest_audit import AUDIT_SCHEMA, AuditRow

# -----------------------------------------------------------------------------
# Constants
# -----------------------------------------------------------------------------

AUDIT_TABLE_FQN = "proj.osp_raw_dev.raw_ingest_audit"

HOUR_A = datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC)
HOUR_B = datetime(2026, 12, 7, 11, 0, 0, tzinfo=UTC)

# pyarrow type -> BigQuery SchemaField type string, used to assert the
# green step builds a schema that matches AUDIT_SCHEMA field by field.
# AUDIT_SCHEMA order is the contract column order (§4.5); the 7 REQUIRED
# fields are the non-null columns, the remaining 9 are NULLABLE.
_PA_TO_BQ_TYPE = {
    "string": "STRING",
    "int64": "INTEGER",
    "timestamp[us, tz=UTC]": "TIMESTAMP",
}


def _expected_schema_fields() -> list[bigquery.SchemaField]:
    out = []
    for field_ in AUDIT_SCHEMA:
        bq_type = _PA_TO_BQ_TYPE[str(field_.type)]
        mode = "NULLABLE" if field_.nullable else "REQUIRED"
        out.append(bigquery.SchemaField(field_.name, bq_type, mode=mode))
    return out


def _make_audit_row(
    *,
    ingest_run_id: str = "run_1",
    event_hour: datetime = HOUR_A,
    trigger: str = "schedule",
    attempt_number: int = 1,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    outcome: str = "success",
    failure_mode: str | None = None,
    http_status: int | None = 200,
    bytes_downloaded: int | None = 1234,
    lines_read: int | None = 10,
    parquet_rows: int | None = 10,
    rows_loaded: int | None = 10,
    gcs_uri: str | None = "gs://osp-raw-events-dev/2026/12/07/10.parquet",
    bq_load_job_id: str | None = "job_abc",
    error_message: str | None = None,
) -> AuditRow:
    return AuditRow(
        ingest_run_id=ingest_run_id,
        event_hour=event_hour,
        trigger=cast(Any, trigger),
        attempt_number=attempt_number,
        started_at=started_at or event_hour,
        finished_at=finished_at or event_hour,
        outcome=cast(Any, outcome),
        failure_mode=failure_mode,
        http_status=http_status,
        bytes_downloaded=bytes_downloaded,
        lines_read=lines_read,
        parquet_rows=parquet_rows,
        rows_loaded=rows_loaded,
        gcs_uri=gcs_uri,
        bq_load_job_id=bq_load_job_id,
        error_message=error_message,
    )


def _row_dict(row: AuditRow) -> dict[str, Any]:
    """Shape a BQ Row returned by ``list_rows`` would take.

    ``bigquery.Row`` supports ``row["name"]`` and ``dict(row)``; a plain
    dict satisfies both for the green adapter's lookups.
    """
    return {
        "ingest_run_id": row.ingest_run_id,
        "event_hour": row.event_hour,
        "trigger": row.trigger,
        "attempt_number": row.attempt_number,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "outcome": row.outcome,
        "failure_mode": row.failure_mode,
        "http_status": row.http_status,
        "bytes_downloaded": row.bytes_downloaded,
        "lines_read": row.lines_read,
        "parquet_rows": row.parquet_rows,
        "rows_loaded": row.rows_loaded,
        "gcs_uri": row.gcs_uri,
        "bq_load_job_id": row.bq_load_job_id,
        "error_message": row.error_message,
    }


# -----------------------------------------------------------------------------
# Hand-rolled fakes (no Mock/MagicMock).
# -----------------------------------------------------------------------------


@dataclass
class FakeLoadJob:
    job_id: str = "job_default"
    output_rows: int = 0
    result_calls: list[None] = field(default_factory=list)

    def result(self) -> None:
        self.result_calls.append(None)


@dataclass
class FakeBQSDKClient:
    """Fake standing in for ``google.cloud.bigquery.Client``."""

    list_rows_return: list[dict[str, Any]] = field(default_factory=list)
    load_job_return: FakeLoadJob = field(default_factory=FakeLoadJob)
    list_rows_calls: list[str] = field(default_factory=list)
    load_json_calls: list[dict[str, Any]] = field(default_factory=list)

    def list_rows(self, table: str) -> list[dict[str, Any]]:
        self.list_rows_calls.append(table)
        return self.list_rows_return

    def load_table_from_json(
        self,
        json_rows: list[dict[str, Any]],
        destination: str,
        *,
        job_config: bigquery.LoadJobConfig,
    ) -> FakeLoadJob:
        self.load_json_calls.append(
            {
                "json_rows": json_rows,
                "destination": destination,
                "job_config": job_config,
            }
        )
        return self.load_job_return


# -----------------------------------------------------------------------------
# fetch_prior_attempts
# -----------------------------------------------------------------------------


class TestFetchPriorAttempts:
    def test_returns_empty_list_when_table_has_no_rows(self) -> None:
        # No rows at all -> no prior attempts.
        fake = FakeBQSDKClient(list_rows_return=[])
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.fetch_prior_attempts(table_fqn=AUDIT_TABLE_FQN, event_hour=HOUR_A)

        assert got == []

    def test_returns_empty_list_when_no_rows_match_event_hour(self) -> None:
        # Rows exist but all are for a different hour -> empty.
        other_hour = _row_dict(_make_audit_row(event_hour=HOUR_B))
        fake = FakeBQSDKClient(list_rows_return=[other_hour])
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.fetch_prior_attempts(table_fqn=AUDIT_TABLE_FQN, event_hour=HOUR_A)

        assert got == []

    def test_filters_by_event_hour(self) -> None:
        # Two rows for HOUR_A, one for HOUR_B; asking for HOUR_A returns 2.
        a1 = _make_audit_row(ingest_run_id="run_a1", event_hour=HOUR_A)
        a2 = _make_audit_row(ingest_run_id="run_a2", event_hour=HOUR_A)
        b1 = _make_audit_row(ingest_run_id="run_b1", event_hour=HOUR_B)
        fake = FakeBQSDKClient(
            list_rows_return=[_row_dict(a1), _row_dict(b1), _row_dict(a2)]
        )
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.fetch_prior_attempts(table_fqn=AUDIT_TABLE_FQN, event_hour=HOUR_A)

        got_ids = sorted(r.ingest_run_id for r in got)
        assert got_ids == ["run_a1", "run_a2"]

    def test_populates_all_sixteen_fields(self) -> None:
        # Each column in §4.5 survives the round-trip from the BQ row
        # back into AuditRow.
        started = datetime(2026, 12, 7, 10, 0, 5, tzinfo=UTC)
        finished = datetime(2026, 12, 7, 10, 0, 42, tzinfo=UTC)
        source = _make_audit_row(
            ingest_run_id="run_full",
            event_hour=HOUR_A,
            trigger="replay",
            attempt_number=1,
            started_at=started,
            finished_at=finished,
            outcome="failed",
            failure_mode="FM-06",
            http_status=200,
            bytes_downloaded=4096,
            lines_read=100,
            parquet_rows=99,
            rows_loaded=99,
            gcs_uri="gs://bucket/2026/12/07/10.parquet",
            bq_load_job_id="job_xyz",
            error_message="line 42: invalid actor",
        )
        fake = FakeBQSDKClient(list_rows_return=[_row_dict(source)])
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.fetch_prior_attempts(table_fqn=AUDIT_TABLE_FQN, event_hour=HOUR_A)

        assert got == [source]

    def test_nullable_fields_come_back_as_none(self) -> None:
        # §4.5: the 9 nullable columns. A row with them unset round-trips
        # as None, not "" or 0.
        source = _make_audit_row(
            ingest_run_id="run_nulls",
            event_hour=HOUR_A,
            outcome="missing",
            failure_mode=None,
            http_status=None,
            bytes_downloaded=None,
            lines_read=None,
            parquet_rows=None,
            rows_loaded=None,
            gcs_uri=None,
            bq_load_job_id=None,
            error_message=None,
        )
        fake = FakeBQSDKClient(list_rows_return=[_row_dict(source)])
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        got = adapter.fetch_prior_attempts(table_fqn=AUDIT_TABLE_FQN, event_hour=HOUR_A)

        assert len(got) == 1
        r = got[0]
        assert r.failure_mode is None
        assert r.http_status is None
        assert r.bytes_downloaded is None
        assert r.lines_read is None
        assert r.parquet_rows is None
        assert r.rows_loaded is None
        assert r.gcs_uri is None
        assert r.bq_load_job_id is None
        assert r.error_message is None

    def test_passes_table_fqn_to_list_rows(self) -> None:
        # Read happens via tabledata.list on the given table, not a query
        # (§4.5: "using tabledata.list (free) rather than a query").
        fake = FakeBQSDKClient(list_rows_return=[])
        adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))

        adapter.fetch_prior_attempts(table_fqn=AUDIT_TABLE_FQN, event_hour=HOUR_A)

        assert fake.list_rows_calls == [AUDIT_TABLE_FQN]


# -----------------------------------------------------------------------------
# append_audit_row
# -----------------------------------------------------------------------------


def _call_append(
    fake: FakeBQSDKClient,
    *,
    row: AuditRow | None = None,
    table_fqn: str = AUDIT_TABLE_FQN,
    labels: dict[str, str] | None = None,
) -> None:
    adapter = BigQueryAdapter(client=cast(bigquery.Client, fake))
    adapter.append_audit_row(
        table_fqn=table_fqn,
        row=row or _make_audit_row(),
        labels=labels or {"component": "ingest"},
    )


class TestAppendAuditRow:
    def test_destination_is_the_given_table_fqn(self) -> None:
        # §4.5: append, not partitioned decorator — the audit table is
        # unpartitioned.
        fake = FakeBQSDKClient()
        _call_append(fake)

        assert len(fake.load_json_calls) == 1
        assert fake.load_json_calls[0]["destination"] == AUDIT_TABLE_FQN

    def test_passes_one_row_as_a_single_element_list(self) -> None:
        # load_table_from_json takes a list; this adapter appends exactly
        # one row per attempt.
        row = _make_audit_row(ingest_run_id="run_single")
        fake = FakeBQSDKClient()
        _call_append(fake, row=row)

        json_rows = fake.load_json_calls[0]["json_rows"]
        assert len(json_rows) == 1
        # Row value survives — serialised form may be a dict with
        # str/ISO-8601 values, but ingest_run_id is a plain string.
        payload = json_rows[0]
        assert isinstance(payload, dict)
        assert payload["ingest_run_id"] == "run_single"

    def test_job_config_source_format_is_newline_delimited_json(self) -> None:
        fake = FakeBQSDKClient()
        _call_append(fake)

        job_config = fake.load_json_calls[0]["job_config"]
        assert job_config.source_format == bigquery.SourceFormat.NEWLINE_DELIMITED_JSON

    def test_job_config_write_disposition_is_write_append(self) -> None:
        # §4.5: writes are appends, never DML.
        fake = FakeBQSDKClient()
        _call_append(fake)

        job_config = fake.load_json_calls[0]["job_config"]
        assert job_config.write_disposition == bigquery.WriteDisposition.WRITE_APPEND

    def test_job_config_schema_matches_audit_schema_sixteen_fields(self) -> None:
        # §4.5: 16 columns in a fixed order; 7 REQUIRED, 9 NULLABLE.
        # The adapter builds the LoadJobConfig schema from AUDIT_SCHEMA.
        fake = FakeBQSDKClient()
        _call_append(fake)

        job_config = fake.load_json_calls[0]["job_config"]
        schema = list(job_config.schema or [])
        expected = _expected_schema_fields()

        assert len(schema) == 16
        got_triples = [(f.name, f.field_type, f.mode) for f in schema]
        want_triples = [(f.name, f.field_type, f.mode) for f in expected]
        assert got_triples == want_triples

    def test_labels_pass_through(self) -> None:
        # cost_model.md §10: component label on every billable operation.
        fake = FakeBQSDKClient()
        _call_append(fake, labels={"component": "ingest", "env": "dev"})

        job_config = fake.load_json_calls[0]["job_config"]
        assert job_config.labels == {"component": "ingest", "env": "dev"}

    def test_blocks_on_job_result_so_failures_raise(self) -> None:
        # DECISIONS §6 fail-fast: adapter blocks on job.result() so a
        # failed audit-row write raises inside the adapter.
        fake = FakeBQSDKClient()
        _call_append(fake)

        assert len(fake.load_job_return.result_calls) == 1
