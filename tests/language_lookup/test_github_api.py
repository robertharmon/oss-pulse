"""Red tests for `osp_language.github_api`.

Covers docs/adr/0006-language-lookup.md §3 (pacing threshold, rate-limit
state) and §5 (per-repo FM-16 routing table); data_contract.md §5.7 for
the cache-feeding fields.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from osp_language.github_api import (
    RateLimitState,
    github_repo_url,
    parse_response,
    should_pause,
)

# -----------------------------------------------------------------------------
# github_repo_url
# -----------------------------------------------------------------------------


def test_github_repo_url_happy_path() -> None:
    assert (
        github_repo_url("anthropics", "claude-code")
        == "https://api.github.com/repos/anthropics/claude-code"
    )


def test_github_repo_url_rejects_empty_owner() -> None:
    with pytest.raises(ValueError):
        github_repo_url("", "claude-code")


def test_github_repo_url_rejects_empty_name() -> None:
    with pytest.raises(ValueError):
        github_repo_url("anthropics", "")


def test_github_repo_url_rejects_slash_in_owner() -> None:
    with pytest.raises(ValueError):
        github_repo_url("anthropics/evil", "claude-code")


def test_github_repo_url_rejects_slash_in_name() -> None:
    with pytest.raises(ValueError):
        github_repo_url("anthropics", "claude/code")


# -----------------------------------------------------------------------------
# parse_response — 200 happy paths
# -----------------------------------------------------------------------------

# Unix timestamp 1735689600 == 2025-01-01 00:00:00 UTC (stable epoch).
_RESET_EPOCH = 1735689600
_RESET_AT = datetime(2025, 1, 1, 0, 0, 0, tzinfo=UTC)

_HEADERS_OK: dict[str, str] = {
    "X-RateLimit-Remaining": "4987",
    "X-RateLimit-Reset": str(_RESET_EPOCH),
}


def test_parse_response_200_with_language() -> None:
    body = b'{"language": "Python", "name": "claude-code"}'
    resp = parse_response(200, _HEADERS_OK, body)
    assert resp.http_status == 200
    assert resp.primary_language == "Python"
    assert resp.not_found is False
    assert resp.rate_limit.remaining == 4987
    assert resp.rate_limit.reset_at == _RESET_AT


def test_parse_response_200_with_null_language() -> None:
    body = b'{"language": null, "name": "foo"}'
    resp = parse_response(200, _HEADERS_OK, body)
    assert resp.http_status == 200
    assert resp.primary_language is None
    assert resp.not_found is False


# -----------------------------------------------------------------------------
# parse_response — 200 malformed → ValueError (FM-06-adjacent per docstring)
# -----------------------------------------------------------------------------


def test_parse_response_200_missing_language_key_raises() -> None:
    body = b'{"name": "foo"}'
    with pytest.raises(ValueError):
        parse_response(200, _HEADERS_OK, body)


def test_parse_response_200_non_json_body_raises() -> None:
    body = b"this is not json"
    with pytest.raises(ValueError):
        parse_response(200, _HEADERS_OK, body)


def test_parse_response_200_json_array_not_object_raises() -> None:
    body = b"[1, 2, 3]"
    with pytest.raises(ValueError):
        parse_response(200, _HEADERS_OK, body)


@pytest.mark.parametrize(
    ("body", "scenario"),
    [
        (b'{"language": 123}', "number"),
        (b'{"language": true}', "boolean"),
    ],
    ids=["number", "boolean"],
)
def test_parse_response_200_wrong_type_language_raises(
    body: bytes, scenario: str
) -> None:
    """Contract §5.7: primary_language is str or None. A number or
    boolean under the ``language`` key must raise ValueError; otherwise
    non-string values would flow through into CacheRow.
    """
    with pytest.raises(ValueError):
        parse_response(200, _HEADERS_OK, body)


# -----------------------------------------------------------------------------
# parse_response — 404
# -----------------------------------------------------------------------------


def test_parse_response_404_empty_body() -> None:
    resp = parse_response(404, _HEADERS_OK, b"")
    assert resp.http_status == 404
    assert resp.primary_language is None
    assert resp.not_found is True


def test_parse_response_404_with_message_body() -> None:
    body = b'{"message": "Not Found", "documentation_url": "..."}'
    resp = parse_response(404, _HEADERS_OK, body)
    assert resp.http_status == 404
    assert resp.primary_language is None
    assert resp.not_found is True


# -----------------------------------------------------------------------------
# parse_response — 403, 429, 5xx: do not raise, language None, not_found False
# -----------------------------------------------------------------------------


@pytest.mark.parametrize("status", [403, 429, 500, 502, 503])
def test_parse_response_non_404_errors(status: int) -> None:
    body = b'{"message": "rate limit or server error"}'
    resp = parse_response(status, _HEADERS_OK, body)
    assert resp.http_status == status
    assert resp.primary_language is None
    assert resp.not_found is False


# -----------------------------------------------------------------------------
# parse_response — rate-limit header parsing
# -----------------------------------------------------------------------------


def test_parse_response_rate_limit_headers_parsed() -> None:
    body = b'{"language": "Go"}'
    resp = parse_response(200, _HEADERS_OK, body)
    assert resp.rate_limit == RateLimitState(remaining=4987, reset_at=_RESET_AT)


def test_parse_response_missing_rate_limit_headers_defaults_safe() -> None:
    """On a 500 with no rate-limit headers, state defaults to
    remaining=0 / reset_at=epoch so the caller pauses safely.
    """
    resp = parse_response(500, {}, b"")
    assert resp.rate_limit.remaining == 0
    assert resp.rate_limit.reset_at == datetime(1970, 1, 1, tzinfo=UTC)


def test_parse_response_header_lookup_is_case_insensitive() -> None:
    """HTTP headers are case-insensitive; test lowercase casing too."""
    headers = {
        "x-ratelimit-remaining": "123",
        "x-ratelimit-reset": str(_RESET_EPOCH),
    }
    resp = parse_response(200, headers, b'{"language": "Python"}')
    assert resp.rate_limit.remaining == 123
    assert resp.rate_limit.reset_at == _RESET_AT


# -----------------------------------------------------------------------------
# should_pause — ADR 0006 §3 (threshold inclusive at 50)
# -----------------------------------------------------------------------------


def _state(remaining: int) -> RateLimitState:
    return RateLimitState(remaining=remaining, reset_at=_RESET_AT)


def test_should_pause_remaining_above_threshold_is_false() -> None:
    assert should_pause(_state(51)) is False


def test_should_pause_remaining_at_threshold_is_true() -> None:
    """Docstring: True iff remaining <= threshold. 50 is inclusive."""
    assert should_pause(_state(50)) is True


def test_should_pause_remaining_below_threshold_is_true() -> None:
    assert should_pause(_state(49)) is True


def test_should_pause_remaining_zero_is_true() -> None:
    assert should_pause(_state(0)) is True


def test_should_pause_well_above_threshold_is_false() -> None:
    assert should_pause(_state(5000)) is False


def test_should_pause_custom_threshold_kwarg() -> None:
    assert should_pause(_state(100), threshold=200) is True


def test_should_pause_custom_threshold_kwarg_above() -> None:
    assert should_pause(_state(300), threshold=200) is False
