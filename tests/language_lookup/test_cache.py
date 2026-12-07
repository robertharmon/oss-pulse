"""Red tests for `osp_language.cache`.

Covers data_contract.md §5.7 (`repo_primary_language` schema + semantics)
and docs/adr/0006-language-lookup.md §2 (cache-table shape) and §3
(priority order with the (b)-steady-state note).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pyarrow as pa  # type: ignore[import-untyped]
import pytest
from osp_language.cache import (
    CACHE_SCHEMA,
    CacheRow,
    build_cache_row,
    prioritize,
)
from osp_language.github_api import GitHubResponse, RateLimitState

# -----------------------------------------------------------------------------
# CACHE_SCHEMA — data_contract.md §5.7
# -----------------------------------------------------------------------------

_UTC_US = pa.timestamp("us", tz="UTC")

# Contract §5.7 column table, in declaration order.
_CONTRACT_FIELDS: list[tuple[str, pa.DataType, bool]] = [
    ("repo_id", pa.int64(), False),
    ("primary_language", pa.string(), True),
    ("fetched_at", _UTC_US, False),
    ("http_status", pa.int64(), False),
    ("not_found", pa.bool_(), False),
]


def test_cache_schema_has_five_fields() -> None:
    assert len(CACHE_SCHEMA) == 5


def test_cache_schema_field_names_in_contract_order() -> None:
    expected = [name for name, _t, _n in _CONTRACT_FIELDS]
    assert CACHE_SCHEMA.names == expected


@pytest.mark.parametrize(
    ("name", "arrow_type", "nullable"),
    _CONTRACT_FIELDS,
    ids=[name for name, _t, _n in _CONTRACT_FIELDS],
)
def test_cache_schema_field_type_and_nullability(
    name: str, arrow_type: pa.DataType, nullable: bool
) -> None:
    assert name in CACHE_SCHEMA.names, (
        f"CACHE_SCHEMA is missing contract §5.7 column {name!r}"
    )
    field = CACHE_SCHEMA.field(name)
    assert field.type == arrow_type
    assert field.nullable is nullable


# -----------------------------------------------------------------------------
# build_cache_row — data_contract.md §5.7
# -----------------------------------------------------------------------------

_NOW = datetime(2026, 12, 7, 2, 0, 0, tzinfo=UTC)
_RL = RateLimitState(remaining=5000, reset_at=_NOW)


def _response(
    *,
    status: int,
    language: str | None,
    not_found: bool,
) -> GitHubResponse:
    return GitHubResponse(
        http_status=status,
        primary_language=language,
        not_found=not_found,
        rate_limit=_RL,
    )


def test_build_cache_row_200_with_language() -> None:
    resp = _response(status=200, language="Python", not_found=False)
    row = build_cache_row(repo_id=42, response=resp, fetched_at=_NOW)
    assert isinstance(row, CacheRow)
    assert row.repo_id == 42
    assert row.primary_language == "Python"
    assert row.http_status == 200
    assert row.not_found is False
    assert row.fetched_at == _NOW


def test_build_cache_row_200_with_null_language() -> None:
    resp = _response(status=200, language=None, not_found=False)
    row = build_cache_row(repo_id=7, response=resp, fetched_at=_NOW)
    assert row.repo_id == 7
    assert row.primary_language is None
    assert row.http_status == 200
    assert row.not_found is False
    assert row.fetched_at == _NOW


def test_build_cache_row_404_not_found() -> None:
    resp = _response(status=404, language=None, not_found=True)
    row = build_cache_row(repo_id=99, response=resp, fetched_at=_NOW)
    assert row.repo_id == 99
    assert row.primary_language is None
    assert row.http_status == 404
    assert row.not_found is True
    assert row.fetched_at == _NOW


def test_build_cache_row_stamps_fetched_at_from_kwarg_not_clock() -> None:
    """``fetched_at`` is taken from the keyword argument, not derived
    from the response or wall-clock, so callers can control the clock.
    """
    resp = _response(status=200, language="Rust", not_found=False)
    custom_ts = datetime(2020, 1, 1, 0, 0, 0, tzinfo=UTC)
    row = build_cache_row(repo_id=1, response=resp, fetched_at=custom_ts)
    assert row.fetched_at == custom_ts


# -----------------------------------------------------------------------------
# prioritize — ADR 0006 §3
# -----------------------------------------------------------------------------


def _cache_row(
    *, repo_id: int, fetched_at: datetime, language: str | None = "Python"
) -> CacheRow:
    return CacheRow(
        repo_id=repo_id,
        primary_language=language,
        fetched_at=fetched_at,
        http_status=200,
        not_found=False,
    )


def test_prioritize_empty_input() -> None:
    assert prioritize([], cache_snapshot={}, now=_NOW) == []


def test_prioritize_all_new_sorted_by_repo_id() -> None:
    """Bucket (a) only. Input out of order → output sorted ascending by repo_id."""
    result = prioritize([30, 10, 20], cache_snapshot={}, now=_NOW)
    assert result == [10, 20, 30]


def test_prioritize_mix_a_c_d_no_b() -> None:
    """(a) new sorted by id; then (c) routine (>=7 days) oldest-first;
    then (d) not-yet-due oldest-first. No (b) stale rows present.
    """
    # id 1: new (not in snapshot)
    # id 2: new (not in snapshot)
    # id 3: routine — 10 days old
    # id 4: routine — 8 days old
    # id 5: not-yet-due — 3 days old
    # id 6: not-yet-due — 1 day old
    snapshot: dict[int, CacheRow] = {
        3: _cache_row(repo_id=3, fetched_at=_NOW - timedelta(days=10)),
        4: _cache_row(repo_id=4, fetched_at=_NOW - timedelta(days=8)),
        5: _cache_row(repo_id=5, fetched_at=_NOW - timedelta(days=3)),
        6: _cache_row(repo_id=6, fetched_at=_NOW - timedelta(days=1)),
    }
    # Input out of order, but output follows bucket order.
    result = prioritize([6, 5, 4, 3, 2, 1], cache_snapshot=snapshot, now=_NOW)
    # bucket (a) sorted by id: [1, 2]
    # bucket (c) oldest-first: id 3 (10d) then id 4 (8d)
    # bucket (d) oldest-first: id 5 (3d) then id 6 (1d)
    assert result == [1, 2, 3, 4, 5, 6]


def test_prioritize_bucket_order_b_before_c_before_d() -> None:
    """ADR 0006 §3: within non-new, (b) stale then (c) routine then (d)."""
    snapshot: dict[int, CacheRow] = {
        # id 100: stale, 16 days old → bucket (b)
        100: _cache_row(repo_id=100, fetched_at=_NOW - timedelta(days=16)),
        # id 200: routine, 10 days old → bucket (c)
        200: _cache_row(repo_id=200, fetched_at=_NOW - timedelta(days=10)),
        # id 300: not yet due, 3 days old → bucket (d)
        300: _cache_row(repo_id=300, fetched_at=_NOW - timedelta(days=3)),
    }
    # id 50 is new → bucket (a) comes first.
    result = prioritize([300, 200, 100, 50], cache_snapshot=snapshot, now=_NOW)
    assert result == [50, 100, 200, 300]


def test_prioritize_very_old_stale_not_dropped() -> None:
    """Output length equals input length even for a 100-day-old row (bucket b)."""
    snapshot: dict[int, CacheRow] = {
        7: _cache_row(repo_id=7, fetched_at=_NOW - timedelta(days=100)),
    }
    result = prioritize([7], cache_snapshot=snapshot, now=_NOW)
    assert result == [7]
    assert len(result) == 1


def test_prioritize_deterministic_regardless_of_input_order() -> None:
    """ADR 0006 §3: input order must not affect output order."""
    snapshot: dict[int, CacheRow] = {
        2: _cache_row(repo_id=2, fetched_at=_NOW - timedelta(days=16)),
        3: _cache_row(repo_id=3, fetched_at=_NOW - timedelta(days=10)),
        4: _cache_row(repo_id=4, fetched_at=_NOW - timedelta(days=3)),
    }
    order_a = prioritize([1, 2, 3, 4, 5], cache_snapshot=snapshot, now=_NOW)
    order_b = prioritize([5, 4, 3, 2, 1], cache_snapshot=snapshot, now=_NOW)
    assert order_a == order_b


def test_prioritize_within_bucket_c_oldest_first() -> None:
    """Within (c), repos are ordered by fetched_at ascending (oldest first)."""
    snapshot: dict[int, CacheRow] = {
        11: _cache_row(repo_id=11, fetched_at=_NOW - timedelta(days=8)),
        12: _cache_row(repo_id=12, fetched_at=_NOW - timedelta(days=13)),
        13: _cache_row(repo_id=13, fetched_at=_NOW - timedelta(days=10)),
    }
    result = prioritize([11, 12, 13], cache_snapshot=snapshot, now=_NOW)
    # All bucket (c): oldest first → 12 (13d), 13 (10d), 11 (8d).
    assert result == [12, 13, 11]


def test_prioritize_output_length_matches_input_length() -> None:
    """ADR 0006 §3: 'no repos are dropped.'"""
    snapshot: dict[int, CacheRow] = {
        1: _cache_row(repo_id=1, fetched_at=_NOW - timedelta(days=1)),
        2: _cache_row(repo_id=2, fetched_at=_NOW - timedelta(days=20)),
    }
    candidates = [1, 2, 3, 4, 5]
    result = prioritize(candidates, cache_snapshot=snapshot, now=_NOW)
    assert len(result) == len(candidates)
    assert set(result) == set(candidates)


def test_prioritize_boundary_exactly_14_days_is_stale() -> None:
    """ADR 0006 §3: the 14-day boundary is inclusive — a row whose
    ``fetched_at`` is exactly 14 days before ``now`` lands in bucket
    (b) stale, not bucket (c) routine.
    """
    snapshot: dict[int, CacheRow] = {
        42: _cache_row(repo_id=42, fetched_at=_NOW - timedelta(days=14)),
    }
    result = prioritize([42], cache_snapshot=snapshot, now=_NOW)
    # Single repo, bucket (b) — position 0.
    assert result == [42]


def test_prioritize_boundary_exactly_7_days_is_routine() -> None:
    """ADR 0006 §3: the 7-day boundary is inclusive — a row whose
    ``fetched_at`` is exactly 7 days before ``now`` lands in bucket
    (c) routine, not bucket (d) not-yet-due.
    """
    snapshot: dict[int, CacheRow] = {
        # id 42 at exactly 7 days: should be (c) routine.
        42: _cache_row(repo_id=42, fetched_at=_NOW - timedelta(days=7)),
        # id 99 at 1 day: should be (d) not-yet-due, sorts after.
        99: _cache_row(repo_id=99, fetched_at=_NOW - timedelta(days=1)),
    }
    result = prioritize([42, 99], cache_snapshot=snapshot, now=_NOW)
    # (c) before (d): routine id 42 then not-yet-due id 99.
    assert result == [42, 99]
