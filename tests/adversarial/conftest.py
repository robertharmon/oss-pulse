"""Pytest fixtures shared across the s1 adversarial round.

Also puts this directory on ``sys.path`` so test modules can
``import _s1_helpers`` without needing a package (``__init__.py``) — a
package here would confuse mypy's module resolution with the rest of
``tests/``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    """Zero out backoff sleeps so fetch_hour's retry loop stays fast."""
    import time as _time

    monkeypatch.setattr(_time, "sleep", lambda _s: None)
