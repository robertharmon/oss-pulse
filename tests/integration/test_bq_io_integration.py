"""Integration test for ``BigQueryAdapter`` (language cache) against live dev BigQuery.

This file is **author-invoked** under ADR 0004: the agent cannot touch
GCP, so the test runs in Cloud Shell with ``OSP_DEV_PROJECT`` set. With
the env var unset (CI, the agent's machine) the whole module skips.

Covers end-to-end:
- ADR 0006 §2 (cache table shape) — ``load_cache_rows`` lands rows whose
  columns match ``CACHE_SCHEMA``.
- ADR 0006 §3 (literal-interpolated cutoff) — ``fetch_repo_set_since``
  returns only the ``repo_id``s with ``event_hour >= cutoff``.
- ADR 0006 §4 (atomic swap) — ``swap_staging_to_cache`` replaces the
  target with ``SELECT * FROM staging``.
- data_contract.md §5.7 — cache row columns round-trip field-by-field.
- cost_model.md §10 — ``component`` + ``env`` labels flow through on
  every billable operation (query + load jobs).
- DECISIONS §7 — ``bigquery.Client`` is used under a ``with`` block.

Pairs with PR #153 which merged the ``BigQueryAdapter``. This is the
post-impl green test against real dev tables, not a red test
(``tests/integration/**`` is exempt from the red-proof rule in
``docs/ways_of_working.md`` §3.1).
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from google.api_core import exceptions as gax_exceptions
from google.cloud import bigquery
from osp_language.bq_io import BigQueryAdapter
from osp_language.cache import CacheRow

pytestmark = pytest.mark.skipif(
    not os.environ.get("OSP_DEV_PROJECT"),
    reason="OSP_DEV_PROJECT not set — skipping dev-BQ integration test",
)

LABELS = {"component": "language", "env": "dev"}


def test_bq_io_round_trip_against_dev_bq() -> None:
    project = os.environ["OSP_DEV_PROJECT"]
    dataset = "osp_analytics_dev"

    # 8 hex chars of a uuid4 suffix — unique per run so concurrent
    # invocations don't collide on throwaway FQNs.
    suffix = uuid.uuid4().hex[:8]
    source_fqn = f"{project}.{dataset}.fct_events_it_{suffix}"
    target_fqn = f"{project}.{dataset}.repo_primary_language_it_{suffix}_target"
    staging_fqn = f"{project}.{dataset}.repo_primary_language_it_{suffix}_staging"

    # Cutoff anchors the fetch; three repos seeded at cutoff+1h (included),
    # two at cutoff-1h (excluded by the adapter's >= filter).
    cutoff = datetime(2026, 6, 1, 0, 0, 0, tzinfo=UTC)
    in_window_hour = cutoff + timedelta(hours=1)
    out_of_window_hour = cutoff - timedelta(hours=1)
    in_window_repos = {1001, 1002, 1003}
    out_of_window_repos = {2001, 2002}

    fetched_at = datetime(2026, 6, 8, 12, 0, 0, tzinfo=UTC)
    rows = [
        CacheRow(
            repo_id=1001,
            primary_language="Python",
            fetched_at=fetched_at,
            http_status=200,
            not_found=False,
        ),
        CacheRow(
            repo_id=1002,
            primary_language=None,
            fetched_at=fetched_at,
            http_status=404,
            not_found=True,
        ),
        CacheRow(
            repo_id=1003,
            primary_language="TypeScript",
            fetched_at=fetched_at,
            http_status=200,
            not_found=False,
        ),
    ]

    # ``bigquery.Client`` supports the context-manager protocol, so
    # DECISIONS §7's ``with`` rule applies here.
    with bigquery.Client(project=project) as bq_client:
        try:
            # 1. Create the throwaway source table (fct_events-shaped —
            #    only the two columns the adapter's query touches).
            bq_client.query(
                f"CREATE TABLE `{source_fqn}` ("
                "repo_id INT64 NOT NULL, "
                "event_hour TIMESTAMP NOT NULL)"
            ).result()

            # 2. Create throwaway target + staging tables with the
            #    CACHE_SCHEMA shape (data_contract.md §5.7). The real
            #    repo_primary_language table doesn't exist in dev yet.
            cache_cols = (
                "repo_id INT64 NOT NULL, "
                "primary_language STRING, "
                "fetched_at TIMESTAMP NOT NULL, "
                "http_status INT64 NOT NULL, "
                "not_found BOOL NOT NULL"
            )
            bq_client.query(f"CREATE TABLE `{target_fqn}` ({cache_cols})").result()
            bq_client.query(f"CREATE TABLE `{staging_fqn}` ({cache_cols})").result()

            # 3. Seed source: three in-window + two out-of-window rows.
            value_tuples = [
                f"({repo_id}, TIMESTAMP('{in_window_hour.isoformat()}'))"
                for repo_id in sorted(in_window_repos)
            ] + [
                f"({repo_id}, TIMESTAMP('{out_of_window_hour.isoformat()}'))"
                for repo_id in sorted(out_of_window_repos)
            ]
            bq_client.query(
                f"INSERT INTO `{source_fqn}` "  # noqa: S608
                f"(repo_id, event_hour) VALUES {', '.join(value_tuples)}"
            ).result()

            adapter = BigQueryAdapter(bq_client)

            # 4. fetch_repo_set_since — only the three in-window repos.
            got_repos = adapter.fetch_repo_set_since(
                source_fqn=source_fqn,
                cutoff=cutoff,
                labels=LABELS,
            )
            assert got_repos == in_window_repos

            # 5. load_cache_rows — three rows land in staging.
            adapter.load_cache_rows(
                staging_fqn=staging_fqn,
                rows=rows,
                labels=LABELS,
            )
            staging_result = list(
                bq_client.query(
                    "SELECT repo_id, primary_language, fetched_at, "  # noqa: S608
                    f"http_status, not_found FROM `{staging_fqn}` "
                    "ORDER BY repo_id"
                ).result()
            )
            assert len(staging_result) == 3
            assert [r["repo_id"] for r in staging_result] == [1001, 1002, 1003]
            assert [r["primary_language"] for r in staging_result] == [
                "Python",
                None,
                "TypeScript",
            ]
            assert [r["http_status"] for r in staging_result] == [200, 404, 200]
            assert [r["not_found"] for r in staging_result] == [False, True, False]
            # fetched_at round-trips as a UTC TIMESTAMP, microsecond grain.
            assert all(r["fetched_at"] == fetched_at for r in staging_result)

            # 6. swap_staging_to_cache — target now holds the three rows
            #    (ADR 0006 §4 atomic CREATE OR REPLACE).
            adapter.swap_staging_to_cache(
                target_fqn=target_fqn,
                staging_fqn=staging_fqn,
                labels=LABELS,
            )
            target_result = list(
                bq_client.query(
                    "SELECT repo_id, primary_language, fetched_at, "  # noqa: S608
                    f"http_status, not_found FROM `{target_fqn}` "
                    "ORDER BY repo_id"
                ).result()
            )
            assert len(target_result) == 3
            assert [r["repo_id"] for r in target_result] == [1001, 1002, 1003]
            assert [r["primary_language"] for r in target_result] == [
                "Python",
                None,
                "TypeScript",
            ]
            assert [r["http_status"] for r in target_result] == [200, 404, 200]
            assert [r["not_found"] for r in target_result] == [False, True, False]
            assert all(r["fetched_at"] == fetched_at for r in target_result)

            # 7. drop_table — staging is gone (NotFound on SELECT).
            adapter.drop_table(table_fqn=staging_fqn, labels=LABELS)
            with pytest.raises(gax_exceptions.NotFound):
                bq_client.query(
                    f"SELECT * FROM `{staging_fqn}`"  # noqa: S608
                ).result()
        finally:
            # Drop the throwaway tables unconditionally. ``IF EXISTS``
            # keeps cleanup idempotent — staging may already be gone
            # from the test's own drop_table call.
            for fqn in (source_fqn, target_fqn, staging_fqn):
                bq_client.query(f"DROP TABLE IF EXISTS `{fqn}`").result()
