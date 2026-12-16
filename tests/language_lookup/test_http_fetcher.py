"""Red tests for ``osp_language.http_fetcher.HttpGitHubFetcher`` (M4 PR).

Covers the real HTTP GitHubFetcher (ADR 0006 §3) backed by ``urllib.request``.
The fetcher is constructed with a token + User-Agent + injected ``http_opener``;
``fetch_repo(repo_id)`` must:

- Issue a ``GET`` to ``https://api.github.com/repositories/{repo_id}``.
- Carry ``Authorization: Bearer <token>`` (security.md §3.2 token flow).
- Carry the caller-supplied ``User-Agent``.
- Carry ``Accept: application/vnd.github+json`` and
  ``X-GitHub-Api-Version: 2022-11-28`` (ADR 0006 §3 header pins).
- Return ``(status, headers, body)`` on 200.
- Return ``(status, headers, body)`` on 4xx/5xx without raising — the stdlib
  ``urllib.error.HTTPError`` is caught so FM-16 routing (ADR 0006 §5) can
  inspect 404 and write a NULL row.

Hand-rolled fakes only — no ``unittest.mock``. The ``FakeHttpOpener``
records the Request object(s) it receives and returns a pre-canned
context-manageable response matching ``urllib.response``'s shape
(``.status``, ``.headers``, ``.read()``, context-manager protocol).

Stubs raise ``NotImplementedError`` which IS an accepted red prefix, so tests
assert directly.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request

from osp_language.http_fetcher import HttpGitHubFetcher

# ---------------------------------------------------------------------------
# Fake response shaped like urllib.response.addinfourl.
# ---------------------------------------------------------------------------


@dataclass
class _FakeResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def read(self) -> bytes:
        return self.body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


@dataclass
class FakeHttpOpener:
    """Records every Request passed in; returns a pre-canned response (or
    raises a pre-canned HTTPError).
    """

    response: _FakeResponse | None = None
    http_error: HTTPError | None = None
    calls: list[Request] = field(default_factory=list)

    def __call__(self, request: Request, *args: Any, **kwargs: Any) -> _FakeResponse:
        self.calls.append(request)
        if self.http_error is not None:
            raise self.http_error
        assert self.response is not None, "FakeHttpOpener needs a response or an error"
        return self.response


def _ok_opener(
    *,
    status: int = 200,
    headers: Mapping[str, str] | None = None,
    body: bytes = b"{}",
) -> FakeHttpOpener:
    return FakeHttpOpener(
        response=_FakeResponse(
            status=status,
            headers=dict(headers or {}),
            body=body,
        ),
    )


def _make_fetcher(
    *,
    opener: FakeHttpOpener,
    token: str = "ghp_test_token",  # noqa: S107 — test fixture, not a real secret
    user_agent: str = "osp-language/0.1",
) -> HttpGitHubFetcher:
    return HttpGitHubFetcher(
        token=token,
        user_agent=user_agent,
        http_opener=opener,
    )


# ===========================================================================
# URL + headers.
# ===========================================================================


def test_fetch_repo_url_targets_repositories_by_id_endpoint() -> None:
    """Test 11 — fetch_repo(12345) hits /repositories/12345 (ADR 0006 §3)."""
    opener = _ok_opener()
    fetcher = _make_fetcher(opener=opener)
    fetcher.fetch_repo(repo_id=12345)
    assert len(opener.calls) == 1
    assert opener.calls[0].full_url == "https://api.github.com/repositories/12345"


def test_fetch_repo_sets_authorization_bearer_header_from_token() -> None:
    """Test 12 — Authorization: Bearer <token> (security.md §3.2)."""
    opener = _ok_opener()
    fetcher = _make_fetcher(opener=opener, token="ghp_abc123")  # noqa: S106 — test token
    fetcher.fetch_repo(repo_id=1)
    req = opener.calls[0]
    # urllib normalizes header names via .get_header(Capitalized).
    assert req.get_header("Authorization") == "Bearer ghp_abc123"


def test_fetch_repo_sets_user_agent_header_from_constructor() -> None:
    """Test 13 — User-Agent set to the constructor value (GitHub requires UA)."""
    opener = _ok_opener()
    fetcher = _make_fetcher(opener=opener, user_agent="osp-language/9.9")
    fetcher.fetch_repo(repo_id=1)
    assert opener.calls[0].get_header("User-agent") == "osp-language/9.9"


def test_fetch_repo_sets_accept_and_api_version_headers() -> None:
    """Test 14 — Accept + X-GitHub-Api-Version pinned (ADR 0006 §3)."""
    opener = _ok_opener()
    fetcher = _make_fetcher(opener=opener)
    fetcher.fetch_repo(repo_id=1)
    req = opener.calls[0]
    assert req.get_header("Accept") == "application/vnd.github+json"
    assert req.get_header("X-github-api-version") == "2022-11-28"


# ===========================================================================
# Return shape.
# ===========================================================================


def test_fetch_repo_returns_status_headers_body_triple_on_200() -> None:
    """Test 15 — 200 → (status, headers-as-Mapping, body-as-bytes)."""
    headers = {"X-RateLimit-Remaining": "4999", "Content-Type": "application/json"}
    body = b'{"language": "Python"}'
    opener = _ok_opener(status=200, headers=headers, body=body)
    fetcher = _make_fetcher(opener=opener)
    status, returned_headers, returned_body = fetcher.fetch_repo(repo_id=1)
    assert status == 200
    assert returned_headers.get("X-RateLimit-Remaining") == "4999"
    assert returned_body == body


# ===========================================================================
# HTTPError unwrapping (ADR 0006 §5 FM-16 routing).
# ===========================================================================


def test_fetch_repo_unwraps_httperror_404_without_raising() -> None:
    """Test 16 — urllib.error.HTTPError(code=404) is caught; returns triple.

    ADR 0006 §5 FM-16 wants to inspect 4xx/5xx — so 404 must flow back as
    ``(404, headers, body)`` even though urllib's default behavior is to
    raise HTTPError on non-2xx.
    """
    err_body = b'{"message": "Not Found"}'
    err_headers = {"Content-Type": "application/json"}
    http_error = HTTPError(
        url="https://api.github.com/repositories/1",
        code=404,
        msg="Not Found",
        hdrs=err_headers,  # type: ignore[arg-type]
        fp=None,
    )

    # HTTPError.read() returns the fp body; patch via attribute so our fake
    # can hand it back without a real fp.
    def _read_body() -> bytes:
        return err_body

    http_error.read = _read_body  # type: ignore[method-assign,assignment]
    opener = FakeHttpOpener(http_error=http_error)
    fetcher = _make_fetcher(opener=opener)
    with _NoHttpErrorLeaking():
        status, headers, body = fetcher.fetch_repo(repo_id=1)
    assert status == 404
    assert body == err_body
    # Headers should still be surfaced for the parser.
    assert headers.get("Content-Type") == "application/json"


# ---------------------------------------------------------------------------
# Guard: if the fetcher propagates HTTPError instead of unwrapping, surface
# that as an assertion failure (an accepted red prefix) rather than letting
# the HTTPError leak out as an error.
# ---------------------------------------------------------------------------


class _NoHttpErrorLeaking:
    def __enter__(self) -> None:
        return None

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is not None and issubclass(exc_type, HTTPError):
            raise AssertionError(
                f"fetch_repo should unwrap HTTPError, but it propagated: {exc!r}"
            )
        return None
