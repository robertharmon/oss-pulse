"""Pure GitHub REST API shapes for the language lookup (ADR 0006 §3).

Reads:  status, headers and body from one `/repos/{owner}/{repo}` call.
Writes: nothing. This module has no side effects; the HTTP call and
the BigQuery writer live in the (future) `main.py` and `bq_io.py`.

Spec:
- data_contract.md §5.7 (the `repo_primary_language` cache that this
  feeds via `cache.build_cache_row`).
- docs/adr/0006-language-lookup.md §3 (pacing, priority order, 5-minute
  task-timeout grace).
- docs/adr/0006-language-lookup.md §5 (per-repo FM-16 routing).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

# GitHub's REST API host. Pinned as a constant so tests can read it without
# re-deriving the URL shape.
_API_HOST = "https://api.github.com"


def github_repo_url(owner: str, name: str) -> str:
    """Return the `/repos/{owner}/{repo}` URL for one GitHub repository.

    Both arguments must be non-empty and must not contain ``/`` — GitHub
    rejects such owner/name pairs with 404, but we reject them earlier so
    a malformed `repo.name` from `stg_events` doesn't silently shadow a
    real repo's 404.

    Raises:
        ``ValueError`` — ``owner`` or ``name`` is empty or contains ``/``.
    """
    raise NotImplementedError


@dataclass(frozen=True)
class RateLimitState:
    """Primary rate-limit state parsed from a GitHub response.

    Fields come from ``X-RateLimit-Remaining`` and ``X-RateLimit-Reset``
    on every response (success or error). ``remaining`` can be 0 when
    the primary limit is exhausted; ``reset_at`` is the UTC moment when
    the limit refreshes.

    Spec: ADR 0006 §3 "per-request pacing" — when ``remaining <= 50``,
    sleep until ``reset_at`` + 2 s.
    """

    remaining: int
    reset_at: datetime


@dataclass(frozen=True)
class GitHubResponse:
    """Parsed GitHub response, matching the subset the lookup cares about.

    ``http_status`` and ``primary_language`` go straight onto the cache
    row (contract §5.7). ``not_found`` is true iff the status is 404
    (repo deleted, renamed away, or made private — ADR 0006 §5).
    ``rate_limit`` is the state ``parse_response`` extracted from the
    headers, so the pacing rule in ADR 0006 §3 can read it without
    re-parsing the raw response.
    """

    http_status: int
    primary_language: str | None
    not_found: bool
    rate_limit: RateLimitState


def parse_response(
    status: int,
    headers: Mapping[str, str],
    body: bytes,
) -> GitHubResponse:
    """Turn one GitHub REST response into a ``GitHubResponse``.

    - **200:** ``primary_language`` = ``body['language']`` (may be JSON
      ``null``, which becomes Python ``None``); ``not_found = False``.
    - **404:** ``primary_language = None``; ``not_found = True``. The
      body may be empty or carry a message; both are accepted.
    - **403, 429, 5xx, any other 4xx:** ``primary_language = None``;
      ``not_found = False``. The caller interprets the status for
      pacing and FM-16 routing; this function doesn't raise on them.

    ``rate_limit`` is always parsed from the headers. If
    ``X-RateLimit-Remaining`` or ``X-RateLimit-Reset`` is missing (e.g.
    on some 5xx responses), the state defaults to
    ``RateLimitState(remaining=0, reset_at=<epoch>)`` so the caller
    pauses safely rather than hammering.

    Spec: ADR 0006 §3 (pacing), §5 (FM-16 routing), and
    data_contract.md §5.7 (what lands in the cache row).

    Raises:
        ``ValueError`` — ``status`` is 200 but ``body`` isn't valid JSON,
        or is JSON but not an object, or lacks a ``language`` key. This
        is FM-06-adjacent for the lookup: a malformed 200 from GitHub
        means the API changed shape, and silently caching ``None`` would
        make every repo look language-less.
    """
    raise NotImplementedError


# Threshold at which the pacing rule kicks in. ADR 0006 §3 picks 50 to
# leave headroom for any manual calls the author might run alongside.
_PACING_THRESHOLD = 50


def should_pause(state: RateLimitState, *, threshold: int = _PACING_THRESHOLD) -> bool:
    """Decide whether the caller should sleep before the next request.

    ``True`` iff ``state.remaining <= threshold``. The caller's sleep
    target is ``state.reset_at + 2 s`` (ADR 0006 §3).

    Separate from the sleep call so the sleep itself stays testable
    with a mocked clock (``main.py`` concern, not this module's).
    """
    raise NotImplementedError
