"""Shared helpers for the s1 end-of-milestone red-team round.

Not a test module. Houses the GCS fake and the ``urlopen`` monkeypatch
dance so each ``test_s1_<slug>.py`` can stay under the round's "one
attempt per file" rule without duplicating a hundred lines of fakes.
"""

from __future__ import annotations

import dataclasses
import gzip
import json
from typing import Any

import pytest


@dataclasses.dataclass
class FakeBlob:
    name: str
    bucket_name: str
    content_type: str | None = None
    data: bytes | None = None
    _raise_on_upload: BaseException | None = None

    def upload_from_string(self, data: bytes, content_type: str | None = None) -> None:
        if self._raise_on_upload is not None:
            raise self._raise_on_upload
        self.data = data
        self.content_type = content_type


@dataclasses.dataclass
class FakeBucket:
    name: str
    blobs: dict[str, FakeBlob] = dataclasses.field(default_factory=dict)
    _raise_on_upload: BaseException | None = None

    def blob(self, path: str) -> FakeBlob:
        b = FakeBlob(
            name=path,
            bucket_name=self.name,
            _raise_on_upload=self._raise_on_upload,
        )
        self.blobs[path] = b
        return b


@dataclasses.dataclass
class FakeClient:
    buckets: dict[str, FakeBucket] = dataclasses.field(default_factory=dict)
    raise_on_upload: BaseException | None = None

    def bucket(self, name: str) -> FakeBucket:
        if name not in self.buckets:
            self.buckets[name] = FakeBucket(
                name=name, _raise_on_upload=self.raise_on_upload
            )
        return self.buckets[name]


class FakeResponse:
    def __init__(
        self,
        body: bytes,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._body = body
        self.headers = headers or {"Content-Length": str(len(body))}

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *a: object) -> None:
        return None


def install_fake_urlopen(monkeypatch: pytest.MonkeyPatch, fake: Any) -> None:
    def wrapper(url: Any, timeout: Any = None) -> Any:
        return fake(url, timeout=timeout)

    monkeypatch.setattr(
        "osp_ingest.s1_gharchive_hour_to_gcs_parquet.urlopen",
        wrapper,
        raising=False,
    )


def make_event(
    event_id: str,
    created_at: str = "2026-10-05T14:00:00Z",
    event_type: str = "WatchEvent",
    payload: dict[str, Any] | list[Any] | None = None,
    actor: dict[str, Any] | None = None,
    repo: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": event_id,
        "type": event_type,
        "actor": actor if actor is not None else {"id": 42, "login": "octocat"},
        "repo": repo if repo is not None else {"id": 7, "name": "octocat/hello-world"},
        "public": True,
        "created_at": created_at,
        "payload": payload if payload is not None else {"action": "started"},
    }


def gzip_json_lines(objs: list[dict[str, Any]]) -> bytes:
    body = "\n".join(json.dumps(o) for o in objs)
    return gzip.compress(body.encode("utf-8"))
