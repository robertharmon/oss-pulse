"""Red tests for ``osp_language.bq_io.BigQueryAdapter``.

Covers the four ``LanguageCacheBQClient`` Protocol methods implemented on
``BigQueryAdapter``:

- ``fetch_repo_set_since`` — one query job, cutoff *literal-interpolated*
  as ``TIMESTAMP('<iso>')`` (ADR 0006 §3), no query parameters, labels
  threaded.
- ``load_cache_rows`` — ``load_table_from_json`` append into the staging
  table (cost_model §4.4: load jobs free, DML banned). Explicit schema
  built from ``CACHE_SCHEMA`` (5 cols, 4 REQUIRED + 1 NULLABLE).
- ``swap_staging_to_cache`` — one ``CREATE OR REPLACE TABLE ... AS SELECT``
  query (ADR 0006 §4 atomic swap).
- ``drop_table`` — one ``DROP TABLE IF EXISTS`` query. Idempotent.

Pattern mirrors ``tests/ingest/test_bq_adapter_audit.py``: hand-rolled
``@dataclass`` fakes that record calls in lists. No ``unittest.mock``.

Spec:
- ADR 0006 §2, §3, §4 — table shape, literal cutoff, atomic swap.
- data_contract.md §5.7 — cache columns, grain, load-jobs-only writes.
- cost_model.md §4.4 — load jobs free; DML banned.
- cost_model.md §10 — ``component`` + ``env`` labels on every billable op.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

from google.cloud import bigquery
from osp_language.bq_io import BigQueryAdapter
from osp_language.cache import CacheRow

# -----------------------------------------------------------------------------
# Constants
# -----------------------------------------------------------------------------

SOURCE_FQN = "proj.osp_marts_dev.fct_events"
STAGING_FQN = "proj.osp_analytics_dev.repo_primary_language__staging"
TARGET_FQN = "proj.osp_analytics_dev.repo_primary_language"

CUTOFF = datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)
FETCHED_AT = datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)

LABELS = {"component": "language", "env": "dev"}


def _make_cache_row(
    *,
    repo_id: int = 101,
    primary_language: str | None = "Python",
    fetched_at: datetime = FETCHED_AT,
    http_status: int = 200,
    not_found: bool = False,
) -> CacheRow:
    return CacheRow(
        repo_id=repo_id,
        primary_language=primary_language,
        fetched_at=fetched_at,
        http_status=http_status,
        not_found=not_found,
    )


# -----------------------------------------------------------------------------
# Hand-rolled fakes (no Mock/MagicMock).
# -----------------------------------------------------------------------------


@dataclass
class FakeQueryJob:
    rows: list[dict[str, Any]] = field(default_factory=list)
    result_calls: list[None] = field(default_factory=list)

    def result(self) -> Any:
        self.result_calls.append(None)
        return iter(self.rows)

    def __iter__(self) -> Any:
        return iter(self.rows)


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

    query_job_return: FakeQueryJob = field(default_factory=FakeQueryJob)
    load_job_return: FakeLoadJob = field(default_factory=FakeLoadJob)
    list_rows_return: list[dict[str, Any]] = field(default_factory=list)
    query_calls: list[dict[str, Any]] = field(default_factory=list)
    load_json_calls: list[dict[str, Any]] = field(default_factory=list)
    list_rows_calls: list[str] = field(default_factory=list)

    def query(
        self,
        sql: str,
        *,
        job_config: bigquery.QueryJobConfig | None = None,
    ) -> FakeQueryJob:
        self.query_calls.append({"sql": sql, "job_config": job_config})
        return self.query_job_return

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

    def list_rows(self, table: str) -> list[dict[str, Any]]:
        self.list_rows_calls.append(table)
        return self.list_rows_return


def _adapter(fake: FakeBQSDKClient) -> BigQueryAdapter:
    return BigQueryAdapter(client=cast(bigquery.Client, fake))


# -----------------------------------------------------------------------------
# fetch_repo_set_since
# -----------------------------------------------------------------------------


class TestFetchRepoSetSince:
    def test_returns_distinct_repo_id_set(self) -> None:
        # Fake yields three rows; adapter should return the distinct set.
        fake = FakeBQSDKClient(
            query_job_return=FakeQueryJob(
                rows=[{"repo_id": 101}, {"repo_id": 202}, {"repo_id": 303}]
            )
        )

        got = _adapter(fake).fetch_repo_set_since(
            source_fqn=SOURCE_FQN, cutoff=CUTOFF, labels=LABELS
        )

        assert got == {101, 202, 303}

    def test_sql_contains_backtick_quoted_source_fqn(self) -> None:
        # ADR 0006 §3: source table is the fct_events marts table.
        fake = FakeBQSDKClient()

        _adapter(fake).fetch_repo_set_since(
            source_fqn=SOURCE_FQN, cutoff=CUTOFF, labels=LABELS
        )

        sql = fake.query_calls[0]["sql"]
        assert f"`{SOURCE_FQN}`" in sql

    def test_sql_interpolates_cutoff_literally_as_timestamp(self) -> None:
        # ADR 0006 §3: cutoff is literal-interpolated as TIMESTAMP('<iso>')
        # so repeat runs of the same query hit BQ's free result cache.
        fake = FakeBQSDKClient()

        _adapter(fake).fetch_repo_set_since(
            source_fqn=SOURCE_FQN, cutoff=CUTOFF, labels=LABELS
        )

        sql = fake.query_calls[0]["sql"]
        assert CUTOFF.isoformat() in sql
        assert f"TIMESTAMP('{CUTOFF.isoformat()}')" in sql

    def test_sql_does_not_reference_cutoff_parameter(self) -> None:
        # ADR 0006 §3 specifically rejects @cutoff parameterization in
        # favour of literal interpolation.
        fake = FakeBQSDKClient()

        _adapter(fake).fetch_repo_set_since(
            source_fqn=SOURCE_FQN, cutoff=CUTOFF, labels=LABELS
        )

        sql = fake.query_calls[0]["sql"]
        assert "@cutoff" not in sql

    def test_query_job_config_has_no_query_parameters(self) -> None:
        # The literal-interpolation contract means the QueryJobConfig
        # must not carry any query_parameters (ADR 0006 §3).
        fake = FakeBQSDKClient()

        _adapter(fake).fetch_repo_set_since(
            source_fqn=SOURCE_FQN, cutoff=CUTOFF, labels=LABELS
        )

        job_config = fake.query_calls[0]["job_config"]
        assert not job_config.query_parameters

    def test_labels_pass_through_to_query_job_config(self) -> None:
        # cost_model §10: every billable op (query jobs too) carries
        # component + env labels.
        fake = FakeBQSDKClient()

        _adapter(fake).fetch_repo_set_since(
            source_fqn=SOURCE_FQN, cutoff=CUTOFF, labels=LABELS
        )

        job_config = fake.query_calls[0]["job_config"]
        assert job_config.labels == LABELS


# -----------------------------------------------------------------------------
# fetch_existing_cache
# -----------------------------------------------------------------------------


CACHE_FQN = TARGET_FQN


def _cache_row_dict(row: CacheRow) -> dict[str, Any]:
    """Shape a BQ Row returned by ``list_rows`` would take.

    ``bigquery.Row`` supports ``row["name"]`` and ``dict(row)``; a plain
    dict satisfies both for the adapter's lookups. Mirrors
    ``_row_dict`` in ``tests/ingest/test_bq_adapter_audit.py``.
    """
    return {
        "repo_id": row.repo_id,
        "primary_language": row.primary_language,
        "fetched_at": row.fetched_at,
        "http_status": row.http_status,
        "not_found": row.not_found,
    }


class TestFetchExistingCache:
    def test_returns_empty_list_when_table_has_no_rows(self) -> None:
        # ADR 0006 §3 note: no cache == every repo is bucket (a) new;
        # first run post-cutover must not need a bootstrap step.
        fake = FakeBQSDKClient(list_rows_return=[])

        got = _adapter(fake).fetch_existing_cache(cache_fqn=CACHE_FQN, labels=LABELS)

        assert got == []

    def test_preserves_yield_order_without_sorting_or_dedup(self) -> None:
        # Adapter layer is dumb — the orchestrator's prioritize() does
        # the sort / dedup. Three rows yielded A, B, C come back A, B, C
        # — AND the adapter does not dedup repo_id=101 appearing twice.
        a = _make_cache_row(repo_id=303)
        b = _make_cache_row(repo_id=101)
        c = _make_cache_row(repo_id=101)
        fake = FakeBQSDKClient(
            list_rows_return=[
                _cache_row_dict(a),
                _cache_row_dict(b),
                _cache_row_dict(c),
            ]
        )

        got = _adapter(fake).fetch_existing_cache(cache_fqn=CACHE_FQN, labels=LABELS)

        assert [r.repo_id for r in got] == [303, 101, 101]

    def test_populates_all_five_columns(self) -> None:
        # data_contract §5.7: the 5-column cache row. Every column
        # survives the round-trip from the BQ row back into CacheRow.
        source = _make_cache_row(
            repo_id=42,
            primary_language="Rust",
            fetched_at=FETCHED_AT,
            http_status=200,
            not_found=False,
        )
        fake = FakeBQSDKClient(list_rows_return=[_cache_row_dict(source)])

        got = _adapter(fake).fetch_existing_cache(cache_fqn=CACHE_FQN, labels=LABELS)

        assert got == [source]

    def test_fm16_null_path_round_trips(self) -> None:
        # ADR 0006 §5 FM-16: 404 Not Found writes a row with
        # primary_language=None, not_found=True, http_status=404.
        # Nullable primary_language must come back as None, not "".
        source = _make_cache_row(
            repo_id=7,
            primary_language=None,
            fetched_at=FETCHED_AT,
            http_status=404,
            not_found=True,
        )
        fake = FakeBQSDKClient(list_rows_return=[_cache_row_dict(source)])

        got = _adapter(fake).fetch_existing_cache(cache_fqn=CACHE_FQN, labels=LABELS)

        assert len(got) == 1
        row = got[0]
        assert row.primary_language is None
        assert row.not_found is True
        assert row.http_status == 404

    def test_passes_cache_fqn_to_list_rows(self) -> None:
        # The free tabledata.list read gets the cache FQN verbatim —
        # no backticks (not SQL), no suffix.
        fake = FakeBQSDKClient(list_rows_return=[])

        _adapter(fake).fetch_existing_cache(cache_fqn=CACHE_FQN, labels=LABELS)

        assert fake.list_rows_calls == [CACHE_FQN]

    def test_returns_a_list_of_cache_row_instances(self) -> None:
        # Return type is list[CacheRow], not list[dict] and not a
        # generator — prioritize() iterates it more than once in the
        # orchestrator.
        source = _make_cache_row(repo_id=1)
        fake = FakeBQSDKClient(list_rows_return=[_cache_row_dict(source)])

        got = _adapter(fake).fetch_existing_cache(cache_fqn=CACHE_FQN, labels=LABELS)

        assert isinstance(got, list)
        assert all(isinstance(r, CacheRow) for r in got)

    def test_accepts_labels_kwarg_without_raising(self) -> None:
        # Signature symmetry (Protocol docstring): tabledata.list is
        # free so labels aren't billable here, but the method still
        # accepts the kwarg so callers can pass one labels dict to any
        # adapter method uniformly.
        fake = FakeBQSDKClient(list_rows_return=[])

        # Does not raise — stub signature accepts labels= kwarg.
        _adapter(fake).fetch_existing_cache(cache_fqn=CACHE_FQN, labels=LABELS)


# -----------------------------------------------------------------------------
# load_cache_rows
# -----------------------------------------------------------------------------


class TestLoadCacheRows:
    def test_destination_is_staging_fqn(self) -> None:
        # ADR 0006 §4: load lands in staging first, then atomic swap.
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN, rows=[_make_cache_row()], labels=LABELS
        )

        assert fake.load_json_calls[0]["destination"] == STAGING_FQN

    def test_payload_is_list_of_dicts_one_per_row(self) -> None:
        rows = [
            _make_cache_row(repo_id=1),
            _make_cache_row(repo_id=2),
            _make_cache_row(repo_id=3),
        ]
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN, rows=rows, labels=LABELS
        )

        json_rows = fake.load_json_calls[0]["json_rows"]
        assert len(json_rows) == 3
        assert all(isinstance(r, dict) for r in json_rows)
        assert [r["repo_id"] for r in json_rows] == [1, 2, 3]

    def test_payload_serializes_fetched_at_as_iso_8601_string(self) -> None:
        # data_contract §5.7: fetched_at is TIMESTAMP; load_table_from_json
        # expects strings, not datetime objects.
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN,
            rows=[_make_cache_row(fetched_at=FETCHED_AT)],
            labels=LABELS,
        )

        payload = fake.load_json_calls[0]["json_rows"][0]
        assert payload["fetched_at"] == FETCHED_AT.isoformat()
        assert isinstance(payload["fetched_at"], str)

    def test_job_config_source_format_is_newline_delimited_json(self) -> None:
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN, rows=[_make_cache_row()], labels=LABELS
        )

        job_config = fake.load_json_calls[0]["job_config"]
        assert job_config.source_format == bigquery.SourceFormat.NEWLINE_DELIMITED_JSON

    def test_job_config_write_disposition_is_write_append(self) -> None:
        # cost_model §4.4: DML banned; staging is append-only before swap.
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN, rows=[_make_cache_row()], labels=LABELS
        )

        job_config = fake.load_json_calls[0]["job_config"]
        assert job_config.write_disposition == bigquery.WriteDisposition.WRITE_APPEND

    def test_job_config_schema_matches_cache_schema_five_fields(self) -> None:
        # data_contract §5.7 / ADR 0006 §2: 5 columns, 4 REQUIRED + 1
        # NULLABLE (only primary_language is nullable).
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN, rows=[_make_cache_row()], labels=LABELS
        )

        job_config = fake.load_json_calls[0]["job_config"]
        schema = list(job_config.schema or [])
        triples = [(f.name, f.field_type, f.mode) for f in schema]

        assert triples == [
            ("repo_id", "INTEGER", "REQUIRED"),
            ("primary_language", "STRING", "NULLABLE"),
            ("fetched_at", "TIMESTAMP", "REQUIRED"),
            ("http_status", "INTEGER", "REQUIRED"),
            ("not_found", "BOOLEAN", "REQUIRED"),
        ]

    def test_labels_pass_through(self) -> None:
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN, rows=[_make_cache_row()], labels=LABELS
        )

        job_config = fake.load_json_calls[0]["job_config"]
        assert job_config.labels == LABELS

    def test_blocks_on_job_result_so_failures_raise(self) -> None:
        # DECISIONS §6 fail-fast: adapter blocks on job.result() so a
        # failed cache-row load raises inside the adapter.
        fake = FakeBQSDKClient()

        _adapter(fake).load_cache_rows(
            staging_fqn=STAGING_FQN, rows=[_make_cache_row()], labels=LABELS
        )

        assert fake.load_job_return.result_calls == [None]


# -----------------------------------------------------------------------------
# swap_staging_to_cache
# -----------------------------------------------------------------------------


class TestSwapStagingToCache:
    def test_sql_is_create_or_replace_table_as_select(self) -> None:
        # ADR 0006 §4 atomic swap.
        fake = FakeBQSDKClient()

        _adapter(fake).swap_staging_to_cache(
            target_fqn=TARGET_FQN, staging_fqn=STAGING_FQN, labels=LABELS
        )

        sql = fake.query_calls[0]["sql"]

        expected = (
            f"CREATE OR REPLACE TABLE `{TARGET_FQN}` AS SELECT * FROM `{STAGING_FQN}`"  # noqa: S608
        )
        assert sql == expected

    def test_labels_pass_through(self) -> None:
        fake = FakeBQSDKClient()

        _adapter(fake).swap_staging_to_cache(
            target_fqn=TARGET_FQN, staging_fqn=STAGING_FQN, labels=LABELS
        )

        job_config = fake.query_calls[0]["job_config"]
        assert job_config.labels == LABELS

    def test_blocks_on_job_result_so_failures_raise(self) -> None:
        fake = FakeBQSDKClient()

        _adapter(fake).swap_staging_to_cache(
            target_fqn=TARGET_FQN, staging_fqn=STAGING_FQN, labels=LABELS
        )

        assert fake.query_job_return.result_calls == [None]


# -----------------------------------------------------------------------------
# drop_table
# -----------------------------------------------------------------------------


class TestDropTable:
    def test_sql_is_drop_table_if_exists(self) -> None:
        fake = FakeBQSDKClient()

        _adapter(fake).drop_table(table_fqn=STAGING_FQN, labels=LABELS)

        sql = fake.query_calls[0]["sql"]
        assert sql == f"DROP TABLE IF EXISTS `{STAGING_FQN}`"

    def test_labels_pass_through(self) -> None:
        fake = FakeBQSDKClient()

        _adapter(fake).drop_table(table_fqn=STAGING_FQN, labels=LABELS)

        job_config = fake.query_calls[0]["job_config"]
        assert job_config.labels == LABELS

    def test_blocks_on_job_result_so_failures_raise(self) -> None:
        fake = FakeBQSDKClient()

        _adapter(fake).drop_table(table_fqn=STAGING_FQN, labels=LABELS)

        assert fake.query_job_return.result_calls == [None]
