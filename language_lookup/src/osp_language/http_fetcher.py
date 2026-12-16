"""Real HTTP ``GitHubFetcher`` over GitHub's REST API (ADR 0006 §3).

Hits ``https://api.github.com/repositories/{repo_id}`` with:
- ``Authorization: Bearer <token>`` — token from Secret Manager in
  prod, injected into the Cloud Run job's env as ``OSP_GITHUB_TOKEN``
  (security.md §3.2).
- ``User-Agent`` — GitHub requires a non-default UA.
- ``Accept: application/vnd.github+json`` and
  ``X-GitHub-Api-Version: 2022-11-28`` — pin the API version so a
  future GitHub change-shape doesn't silently drift the parser.

Returns the raw ``(status, headers, body)`` triple that
``github_api.parse_response`` expects — the parser owns all status-code
routing, so the fetcher stays dumb. 4xx/5xx responses are **not**
raised as exceptions: ADR 0006 §5's FM-16 routing wants to inspect
them (404 writes a NULL row; 403/429/5xx skips with the previous row
preserved via ``run_once``'s merge). urllib's default behavior is to
raise ``HTTPError`` on non-2xx — this adapter catches and unwraps.

Resource management (DECISIONS §7): no persistent HTTP pool held; each
``fetch_repo`` call opens and closes one TCP connection. GitHub's
weekly ~30k-request budget doesn't justify pooling overhead or a
keep-alive strategy for the first version; revisit if the Cloud Run
job's wall time becomes a bottleneck.

Spec:
- ADR 0006 §3 (per-request pacing — the FETCHER doesn't sleep; the
  orchestrator reads ``RateLimitState`` and decides when to pause),
  §5 (FM-16 per-repo routing — statuses flow through unchanged).
- data_contract.md §5.7 (what lands in the cache row once
  ``parse_response`` interprets the triple).
- security.md §3.2 (GitHub token comes from Secret Manager, injected
  as ``OSP_GITHUB_TOKEN`` env var by Cloud Run; never written to
  disk or logs by this module).
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

# Base URL for GitHub's REST API. Lookup uses the by-id endpoint so the
# orchestrator can query without first resolving owner/name (ADR 0006
# §3 doesn't require the owner/name path).
_API_BASE_URL = "https://api.github.com"

# Pin the GitHub API version so a future schema change — language field
# rename, new required header — breaks loudly at integration-test time
# instead of silently caching the wrong shape.
_API_VERSION = "2022-11-28"


# Type for the injected HTTP opener. Matches the shape of
# ``urllib.request.urlopen`` closely enough to be substituted for tests.
# The adapter calls it with a ``urllib.request.Request`` object and
# expects back something with ``.status``, ``.headers`` (a Mapping), and
# ``.read() -> bytes``.
HttpOpener = Callable[..., Any]


class HttpGitHubFetcher:
    """Concrete ``GitHubFetcher`` backed by ``urllib.request``.

    Constructor takes the GitHub token and a User-Agent string, plus an
    optional ``http_opener`` for test injection (defaults to
    ``urllib.request.urlopen``). Satisfies ``osp_language.run_once.GitHubFetcher``
    structurally.
    """

    def __init__(
        self,
        *,
        token: str,
        user_agent: str,
        http_opener: HttpOpener | None = None,
    ) -> None:
        self._token = token
        self._user_agent = user_agent
        self._http_opener = http_opener

    def fetch_repo(self, repo_id: int) -> tuple[int, Mapping[str, str], bytes]:
        """Issue one ``GET /repositories/{repo_id}`` request and return
        the raw ``(status, headers, body)`` triple for ``parse_response``.

        4xx/5xx responses return the triple with the error status; only
        transport-level failures (DNS, connection reset) propagate.
        """
        # S310 rationale: ruff flags urllib.request.Request on an
        # f-string URL because `file:` / custom schemes could slip in.
        # Here `_API_BASE_URL` is a module-level `https://` constant and
        # `repo_id: int` can't carry a scheme, so no untrusted-scheme
        # risk exists.
        request = urllib.request.Request(  # noqa: S310
            f"{_API_BASE_URL}/repositories/{repo_id}",
            headers={
                "Authorization": f"Bearer {self._token}",
                "User-Agent": self._user_agent,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": _API_VERSION,
            },
        )
        opener = self._http_opener or urllib.request.urlopen
        try:
            with opener(request) as response:
                return (
                    response.status,
                    dict(response.headers),
                    response.read(),
                )
        except urllib.error.HTTPError as error:
            # urllib raises on 4xx/5xx by default; FM-16 routing wants
            # the raw triple so parse_response can handle 404 vs 403 vs
            # 5xx distinctly. Unwrap and return.
            return (error.code, dict(error.headers), error.read())


__all__ = ["HttpGitHubFetcher", "HttpOpener"]
