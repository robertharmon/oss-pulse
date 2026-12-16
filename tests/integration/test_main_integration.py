"""Integration test for ``python -m osp_language`` against live dev BigQuery.

This file is **author-invoked** under ADR 0004: the agent cannot touch
GCP, so the test runs in Cloud Shell with ``OSP_DEV_PROJECT`` set. With
the env var unset (CI, the agent's machine) the whole module skips.

Covers end-to-end:
- ADR 0006 §3 (90-day lookback) — ``fetch_repo_set_since`` only surfaces
  repos with ``event_hour >= now - 90d``; a repo 200 days old is never
  fetched.
- ADR 0006 §3 (priority order) — three bucket-(a) new repos are visited
  in ``repo_id`` ascending order.
- ADR 0006 §5 FM-16 (per-repo routing) — 200 writes the language, 404
  writes NULL + ``not_found=True``, 429 is skipped (no cache row written
  for that repo).
- ADR 0006 §4 (atomic swap) — the ``repo_primary_language`` target is
  populated via staging + ``CREATE OR REPLACE``.
- DECISIONS §4 (FQN overrides) — the env-var overrides point ``main()``
  at throwaway tables so this test doesn't collide with a real run.
- DECISIONS §7 (resource management) — ``bigquery.Client`` is used
  under a ``with`` block.

Per ADR 0006 §7 the test injects a fixture-backed ``GitHubFetcher``
through ``main()``'s ``github_fetcher`` kwarg; no HTTP is made to
github.com. Pairs with PR landing ``main()``'s ``github_fetcher``
injection seam (commit ``b10309a``). This is the post-impl green test
against real dev tables, not a red test (``tests/integration/**`` is
exempt from the red-proof rule in ``docs/ways_of_working.md`` §3.1).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from google.cloud import bigquery
from osp_language.__main__ import main

pytestmark = pytest.mark.skipif(
    not os.environ.get("OSP_DEV_PROJECT"),
    reason="OSP_DEV_PROJECT not set — skipping dev-BQ integration test",
)


@dataclass
class FakeGitHubFetcher:
    """Hand-rolled ``GitHubFetcher`` for the integration test.

    Returns pre-canned ``(status, headers, body)`` triples keyed by
    ``repo_id`` and records every ``fetch_repo`` call in ``calls`` so
    the test can assert on the visitation order (ADR 0006 §3 priority).
    No ``unittest.mock`` — the Protocol is small enough that a dataclass
    with one method matches it structurally.
    """

    responses_by_repo_id: dict[int, tuple[int, dict[str, str], bytes]]
    calls: list[int] = field(default_factory=list)

    def fetch_repo(self, repo_id: int) -> tuple[int, Mapping[str, str], bytes]:
        self.calls.append(repo_id)
        return self.responses_by_repo_id[repo_id]


def test_main_end_to_end_against_dev_bq() -> None:
    project = os.environ["OSP_DEV_PROJECT"]
    dataset = "osp_analytics_dev"

    # 8 hex chars of a uuid4 suffix — unique per run so concurrent
    # invocations don't collide on throwaway FQNs.
    suffix = uuid.uuid4().hex[:8]
    source_fqn = f"{project}.{dataset}.fct_events_it_{suffix}"
    cache_fqn = f"{project}.{dataset}.repo_primary_language_it_{suffix}"
    staging_fqn = f"{project}.{dataset}.repo_primary_language_it_{suffix}__staging"

    # Pin ``now`` so the in-window / out-of-window split is explicit.
    # 90-day cutoff per ADR 0006 §3 _DEFAULT_CUTOFF_DAYS.
    now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
    in_window_hour = now - timedelta(days=30)
    out_of_window_hour = now - timedelta(days=200)

    # Rate-limit reset — a future epoch int so ``parse_response`` builds
    # a sensible ``RateLimitState``. ``now + 1h`` is well after the
    # test's fixed ``now`` and keeps ``should_pause`` happy if anything
    # ever consults it (orchestrator currently doesn't).
    reset_epoch = int((now + timedelta(hours=1)).timestamp())
    headers = {
        "x-ratelimit-remaining": "4999",
        "x-ratelimit-reset": str(reset_epoch),
    }

    fake_fetcher = FakeGitHubFetcher(
        responses_by_repo_id={
            # 200: body is a JSON object with a ``language`` key per
            # github_api.parse_response's contract.
            1001: (200, dict(headers), b'{"language": "Python"}'),
            # 404: not_found=True, primary_language=None.
            1002: (404, dict(headers), b'{"message": "Not Found"}'),
            # 429: FM-16 per-repo skip — no cache row written for 1003.
            1003: (429, dict(headers), b""),
        }
    )

    env_mapping = {
        "OSP_PROJECT_ID": project,
        "OSP_ENV": "dev",
        # Dummy — fetcher is injected so the token is never used by an
        # HTTP call, but parse_env still requires the var to be set.
        "OSP_GITHUB_TOKEN": "dummy",
        "OSP_SOURCE_TABLE_FQN": source_fqn,
        "OSP_CACHE_TABLE_FQN": cache_fqn,
        "OSP_STAGING_TABLE_FQN": staging_fqn,
    }

    # ``bigquery.Client`` supports the context-manager protocol, so
    # DECISIONS §7's ``with`` rule applies here.
    with bigquery.Client(project=project) as bq_client:
        try:
            # 1. Throwaway source table — fct_events-shaped, only the
            #    two columns the adapter's query touches.
            bq_client.query(
                f"CREATE TABLE `{source_fqn}` ("
                "repo_id INT64 NOT NULL, "
                "event_hour TIMESTAMP NOT NULL)"
            ).result()

            # 2. Throwaway cache + staging tables — CACHE_SCHEMA shape
            #    (data_contract.md §5.7): 4 REQUIRED + 1 NULLABLE.
            cache_cols = (
                "repo_id INT64 NOT NULL, "
                "primary_language STRING, "
                "fetched_at TIMESTAMP NOT NULL, "
                "http_status INT64 NOT NULL, "
                "not_found BOOL NOT NULL"
            )
            bq_client.query(f"CREATE TABLE `{cache_fqn}` ({cache_cols})").result()
            bq_client.query(f"CREATE TABLE `{staging_fqn}` ({cache_cols})").result()

            # 3. Seed source: three in-window repos (1001/1002/1003) +
            #    one out-of-window repo (9001) that must never be
            #    fetched. Cache is left empty so all three in-window
            #    repos are bucket-(a) "new".
            in_iso = in_window_hour.isoformat()
            out_iso = out_of_window_hour.isoformat()
            value_tuples = [
                f"(1001, TIMESTAMP('{in_iso}'))",
                f"(1002, TIMESTAMP('{in_iso}'))",
                f"(1003, TIMESTAMP('{in_iso}'))",
                f"(9001, TIMESTAMP('{out_iso}'))",
            ]
            bq_client.query(
                f"INSERT INTO `{source_fqn}` "  # noqa: S608
                f"(repo_id, event_hour) VALUES {', '.join(value_tuples)}"
            ).result()

            # 4. Run main() — returns the Cloud Run exit code.
            exit_code = main(
                env_mapping=env_mapping,
                now=now,
                github_fetcher=fake_fetcher,
            )
            assert exit_code == 0

            # 5. Fetcher saw exactly the three in-window repos, in
            #    repo_id ascending order (bucket-(a) ordering, ADR 0006
            #    §3). 9001 is out-of-window — the 90-day cutoff filters
            #    it out of fetch_repo_set_since so the fetcher never
            #    sees it.
            assert fake_fetcher.calls == [1001, 1002, 1003]
            assert 9001 not in fake_fetcher.calls

            # 6. Final cache table contents.
            cache_rows = list(
                bq_client.query(
                    "SELECT repo_id, primary_language, fetched_at, "  # noqa: S608
                    f"http_status, not_found FROM `{cache_fqn}` "
                    "ORDER BY repo_id"
                ).result()
            )

            # Exactly 2 rows: 1001 (200 → Python) and 1002 (404 →
            # not_found). 1003 was skipped (429, FM-16) and had no
            # prior cache row to carry forward. 9001 was out of window
            # and never fetched.
            assert len(cache_rows) == 2
            assert [r["repo_id"] for r in cache_rows] == [1001, 1002]

            row_1001 = cache_rows[0]
            assert row_1001["primary_language"] == "Python"
            assert row_1001["http_status"] == 200
            assert row_1001["not_found"] is False

            row_1002 = cache_rows[1]
            assert row_1002["primary_language"] is None
            assert row_1002["http_status"] == 404
            assert row_1002["not_found"] is True

            # fetched_at is stamped from ``now`` by build_cache_row.
            assert all(r["fetched_at"] == now for r in cache_rows)
        finally:
            # Drop the throwaway tables unconditionally. ``IF EXISTS``
            # keeps cleanup idempotent — swap + drop may already have
            # removed staging.
            for fqn in (source_fqn, cache_fqn, staging_fqn):
                bq_client.query(f"DROP TABLE IF EXISTS `{fqn}`").result()
