"""Concrete ``Clock`` for the prod run.

Reads:  the system wall clock and ``time.sleep``.
Writes: nothing.

The ``Clock`` Protocol lives in ``osp_language.run_once`` beside the
orchestrator that consumes it (Protocol-first-seam pattern). This
module provides the one real implementation — ``__main__.py`` passes a
``SystemClock`` on prod runs, and unit tests pass hand-rolled fakes.

Spec:
- ADR 0006 §3 (per-request pacing — sleep targets a UTC-aware
  ``X-RateLimit-Reset + 2 s``), §3 step 4 (task-timeout grace — the
  orchestrator computes "budget elapsed" from ``clock.now()`` values).
- DECISIONS §7 (resource management — nothing to close here; the
  clock owns no external resource).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime


class SystemClock:
    """``Clock`` backed by ``datetime.now(UTC)`` and ``time.sleep``.

    Structural implementation — no ``Clock`` inheritance (same pattern
    as ``BigQueryAdapter`` vs ``LanguageCacheBQClient``). Type-checked
    at the call site in ``__main__.py``.
    """

    def now(self) -> datetime:
        return datetime.now(UTC)

    def sleep_until(self, target: datetime) -> None:
        # A target in the past yields a negative delta; ``max(0.0, ...)``
        # turns it into a no-op so pacing stays correct when the
        # rate-limit reset header is already passed.
        delta = (target - datetime.now(UTC)).total_seconds()
        time.sleep(max(0.0, delta))


__all__ = ["SystemClock"]
