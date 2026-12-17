"""Integration test for metamorphic M-01 (ingest idempotency) against live dev BigQuery.

Covers:
- data_contract.md §5.9 M-01: "Ingest the same hour a second time → Raw,
  staging, fact and marts have the same row counts and checksums."
- data_contract.md change log 2026-11-18: "M-01 checksum excludes load
  columns" — the checksum is over content fields (``event_id``,
  ``created_at``, ``payload``), not over load-time fields
  (``ingest_run_id``, ``ingested_at``).

**Scope: ingest layer only.** M-01 claims invariance of raw and of the
downstream staging / fact / mart layers. This test pins the *raw-layer*
half: run ``main()`` twice against the same hour, assert the raw table's
row count and content checksum are unchanged. The downstream half is
intentionally not re-asserted here because:

- The dbt metamorphic unit tests M-02..M-07 (PR #178) pin that the dbt
  models are deterministic over their inputs for small fixtures. Given
  identical raw rows in, downstream layers produce identical rows out
  by construction.
- Running ``dbt build`` twice inside this test would roughly double the
  BigQuery quota cost of every invocation; M-01 downstream invariance
  is already covered cheaply by the unit tests above.

Audit is append-only (contract §4.5: one row per *attempt*, not per
hour), so M-01 does **not** claim audit-row invariance. The test asserts
the audit grew by exactly one success row across the two runs.

This file is **author-invoked** under ADR 0004: the agent cannot touch
GCP, so the test runs in Cloud Shell with ``OSP_DEV_PROJECT`` set. With
the env var unset (CI, the agent's machine) the whole module skips.
``tests/integration/`` is exempt from the red-proof rule
(``docs/ways_of_working.md`` §3.1; ``_EXEMPT_PREFIXES`` in
``scripts/check_red_proof.py``).
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from google.cloud import bigquery, storage

from osp_ingest.__main__ import main
from osp_ingest.bq_adapter import _audit_row_to_json, _audit_schema_fields
from osp_ingest.raw_ingest_audit import AuditRow

pytestmark = [
    pytest.mark.skipif(
        not os.environ.get("OSP_DEV_PROJECT"),
        reason="OSP_DEV_PROJECT not set — skipping dev-BQ integration test",
    ),
]


def _truncate_to_hour(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def _seed_success_row(
    *,
    event_hour: datetime,
    index: int,
) -> AuditRow:
    """Build a prior ``success`` schedule row so the lookback window has
    no retry hours — ``run_once`` attempts only ``prev_hour`` fresh
    (contract §3.3).
    """
    started = event_hour + timedelta(minutes=5)
    finished = event_hour + timedelta(minutes=6)
    return AuditRow(
        ingest_run_id=f"it-m01-seed-{index}-{uuid.uuid4().hex[:8]}",
        event_hour=event_hour,
        trigger=cast(Any, "schedule"),
        attempt_number=1,
        started_at=started,
        finished_at=finished,
        outcome=cast(Any, "success"),
        failure_mode=None,
        http_status=200,
        bytes_downloaded=1024,
        lines_read=10,
        parquet_rows=10,
        rows_loaded=10,
        gcs_uri=f"gs://osp-raw-events-dev/it-m01-seed/{index}.parquet",
        bq_load_job_id=f"seed_job_{index}",
        error_message=None,
    )


@pytest.mark.metamorphic("M-01")
def test_ingest_same_hour_twice_preserves_raw_rows_and_content_checksum() -> None:
    """M-01 at the raw layer: two ``main()`` runs for the same hour leave
    the raw table's row count and content checksum unchanged.

    The second run's s2 load uses ``WRITE_TRUNCATE`` on the hour's
    partition (see ``bq_adapter.py``), so same input → same raw content.
    Load-time columns (``ingest_run_id``, ``ingested_at``) change
    per-attempt by design and are excluded from the checksum per the
    2026-11-18 change-log clarification.
    """
    project = os.environ["OSP_DEV_PROJECT"]
    bucket_name = "osp-raw-events-dev"

    # Pin ``now`` so ``prev_hour`` lands ``hours_back`` hours ago.
    # Default 3: GH Archive publishes at :05-:06 past the hour so the
    # file is live at ~3h; ~3h ago is safely inside the 3-day
    # raw-partition retention so FM-13 doesn't trip. Same hour-choice
    # justification as ``test_main_entrypoint_integration.py``.
    #
    # Overridable via ``OSP_M01_HOUR_OFFSET`` so the author can retry
    # against a different source hour when a specific GH Archive hour
    # hits a transient JSON parse hiccup without waiting on the wall
    # clock. Range: 3..70 — 3 keeps the publish-window margin, 70 keeps
    # the FM-13 3-day retention margin (72h minus a safety buffer).
    hours_back = int(os.environ.get("OSP_M01_HOUR_OFFSET", "3"))
    if not 3 <= hours_back <= 70:
        raise ValueError(f"OSP_M01_HOUR_OFFSET={hours_back} must be between 3 and 70")
    now_arg = datetime.now(UTC) - timedelta(hours=hours_back - 1)
    prev_hour = _truncate_to_hour(now_arg) - timedelta(hours=1)
    window_start = prev_hour - timedelta(hours=24)

    suffix = uuid.uuid4().hex[:8]
    raw_table_name = f"raw_gharchive_events_it_m01_{suffix}"
    audit_table_name = f"raw_ingest_audit_it_m01_{suffix}"
    raw_table_fqn = f"{project}.osp_raw_dev.{raw_table_name}"
    audit_table_fqn = f"{project}.osp_raw_dev.{audit_table_name}"
    raw_source_fqn = f"{project}.osp_raw_dev.raw_gharchive_events"
    audit_source_fqn = f"{project}.osp_raw_dev.raw_ingest_audit"

    blob_path = (
        f"gharchive/year={prev_hour:%Y}/month={prev_hour:%m}"
        f"/day={prev_hour:%d}/hour={prev_hour:%H}.parquet"
    )

    env_mapping = {
        "OSP_PROJECT_ID": project,
        "OSP_ENV": "dev",
        "OSP_RAW_TABLE_FQN": raw_table_fqn,
        "OSP_AUDIT_TABLE_FQN": audit_table_fqn,
    }

    # Content-only checksum query. The contract's raw columns are listed
    # in §4.1; the three non-load content columns relevant for M-01
    # idempotency are ``event_id``, ``created_at`` and ``payload``.
    # ``ingest_run_id`` and ``ingested_at`` are load columns — explicitly
    # excluded per the 2026-11-18 change-log clarification. We fold the
    # three content columns into a stable string per row and
    # ``FARM_FINGERPRINT`` the sorted concatenation so row order doesn't
    # affect the result.
    checksum_sql = (
        "WITH per_row AS ( "  # noqa: S608
        "  SELECT CONCAT( "
        "    CAST(event_id AS STRING), '|', "
        "    CAST(UNIX_MICROS(created_at) AS STRING), '|', "
        "    IFNULL(payload, '') "
        "  ) AS row_str "
        f"  FROM `{raw_table_fqn}` "
        "  WHERE event_hour = @hour "
        ") "
        "SELECT FARM_FINGERPRINT(STRING_AGG(row_str, ',' ORDER BY row_str)) AS fp "
        "FROM per_row"
    )
    count_sql = (
        f"SELECT COUNT(*) AS n FROM `{raw_table_fqn}` "  # noqa: S608
        "WHERE event_hour = @hour"
    )
    audit_success_sql = (
        f"SELECT COUNT(*) AS n FROM `{audit_table_fqn}` "  # noqa: S608
        "WHERE event_hour = @hour AND outcome = 'success'"
    )
    hour_param = [bigquery.ScalarQueryParameter("hour", "TIMESTAMP", prev_hour)]

    # ``bigquery.Client`` supports the context-manager protocol, so
    # DECISIONS §7's ``with`` rule applies here.
    with bigquery.Client(project=project) as bq_client:
        try:
            # 1. Create throwaway tables mirroring the real schemas +
            #    partitioning + retention.
            bq_client.query(
                f"CREATE TABLE `{raw_table_fqn}` LIKE `{raw_source_fqn}`"
            ).result()
            bq_client.query(
                f"CREATE TABLE `{audit_table_fqn}` LIKE `{audit_source_fqn}`"
            ).result()

            # 2. Pre-seed audit with 24 success rows so hours_to_retry
            #    returns [] and only prev_hour attempts fresh. Batched
            #    into ONE load job: BigQuery enforces a per-table
            #    sustained-write rate limit (~1 QPS for load jobs), and
            #    24 back-to-back single-row loads via
            #    ``adapter.append_audit_row`` trips the 429 "too many
            #    table update operations" limit. The adapter's single-row
            #    path is the right shape for prod (one attempt → one
            #    row); the test's fixture seed is not and doesn't need
            #    to use that code path. Reuse the adapter's json-shaping
            #    + schema helpers so a contract column change can't
            #    drift between prod writes and the test's seed.
            seed_rows = [
                _audit_row_to_json(
                    _seed_success_row(
                        event_hour=window_start + timedelta(hours=i),
                        index=i,
                    )
                )
                for i in range(24)
            ]
            seed_job = bq_client.load_table_from_json(
                seed_rows,
                audit_table_fqn,
                job_config=bigquery.LoadJobConfig(
                    schema=_audit_schema_fields(),
                    write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
                ),
            )
            seed_job.result()

            # 3. Run 1 — ingest prev_hour.
            exit_code_1 = main(env_mapping=env_mapping, now=now_arg)
            assert exit_code_1 == 0, "Run 1 did not exit 0"

            raw_count_1 = next(
                iter(
                    bq_client.query(
                        count_sql,
                        job_config=bigquery.QueryJobConfig(query_parameters=hour_param),
                    ).result()
                )
            )["n"]
            raw_checksum_1 = next(
                iter(
                    bq_client.query(
                        checksum_sql,
                        job_config=bigquery.QueryJobConfig(query_parameters=hour_param),
                    ).result()
                )
            )["fp"]
            audit_success_1 = next(
                iter(
                    bq_client.query(
                        audit_success_sql,
                        job_config=bigquery.QueryJobConfig(query_parameters=hour_param),
                    ).result()
                )
            )["n"]

            assert raw_count_1 > 0, (
                "Run 1 wrote zero rows — nothing to assert idempotency over"
            )
            assert audit_success_1 == 1, (
                f"Run 1 expected 1 success audit row, got {audit_success_1}"
            )

            # 4. Run 2 — ingest the SAME hour again.
            exit_code_2 = main(env_mapping=env_mapping, now=now_arg)
            assert exit_code_2 == 0, "Run 2 did not exit 0"

            raw_count_2 = next(
                iter(
                    bq_client.query(
                        count_sql,
                        job_config=bigquery.QueryJobConfig(query_parameters=hour_param),
                    ).result()
                )
            )["n"]
            raw_checksum_2 = next(
                iter(
                    bq_client.query(
                        checksum_sql,
                        job_config=bigquery.QueryJobConfig(query_parameters=hour_param),
                    ).result()
                )
            )["fp"]
            audit_success_2 = next(
                iter(
                    bq_client.query(
                        audit_success_sql,
                        job_config=bigquery.QueryJobConfig(query_parameters=hour_param),
                    ).result()
                )
            )["n"]

            # 5. M-01 assertions at the raw layer.
            assert raw_count_1 == raw_count_2, (
                "M-01 violated: raw row count for the hour changed between "
                f"runs ({raw_count_1} → {raw_count_2}). WRITE_TRUNCATE on "
                "the hour partition should keep the count stable."
            )
            assert raw_checksum_1 == raw_checksum_2, (
                "M-01 violated: raw content checksum for the hour changed "
                f"between runs ({raw_checksum_1} → {raw_checksum_2}). "
                "Checksum excludes ingest_run_id and ingested_at per "
                "contract change log 2026-11-18."
            )
            # Audit is append-only (§4.5): M-01 does *not* claim audit
            # invariance. We pin the shape — one additional success row.
            assert audit_success_2 == audit_success_1 + 1, (
                "Audit grew by an unexpected number of success rows "
                f"({audit_success_1} → {audit_success_2}); contract §4.5 "
                "expects one audit row per attempt."
            )
        finally:
            # Drop throwaway tables unconditionally. Best-effort GCS
            # blob delete — the dev bucket's 7-day lifecycle is the
            # backstop, same pattern as the S22 entrypoint test.
            bq_client.query(f"DROP TABLE IF EXISTS `{raw_table_fqn}`").result()
            bq_client.query(f"DROP TABLE IF EXISTS `{audit_table_fqn}`").result()
            try:
                gcs_client = storage.Client(project=project)
                gcs_client.bucket(bucket_name).blob(blob_path).delete()
            except Exception:  # noqa: S110 - best-effort; lifecycle is the backstop
                pass
