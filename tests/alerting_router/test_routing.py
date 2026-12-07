"""Red tests for `osp_alerting.routing`.

Covers docs/adr/0007-discord-alerts.md §Consequences (the Cloud
Monitoring → Discord reshape shim), the five incident fields Google
documents on its Monitoring notification payload, and RUNBOOK §2-§3
severity symbols. The reshape is pure; these tests have no I/O.
"""

from __future__ import annotations

from typing import Any

import pytest
from osp_alerting.routing import (
    _DISCORD_CONTENT_MAX,
    _format_started_at,
    reshape_alert_to_discord,
)

# Stable epoch used across all tests: 1735689600 == 2025-01-01T00:00:00+00:00.
# Chosen because it's an even boundary (y/m/d/h/m/s all zero) so the ISO
# rendering has no ambiguity to argue with.
_EPOCH = 1735689600
_ISO = "2025-01-01T00:00:00+00:00"

_UNKNOWN = "(unknown)"


def _incident(**overrides: Any) -> dict[str, Any]:
    """A fully-populated incident dict; overrides replace or drop fields.

    Pass ``field=None`` to drop a key (simulating Google omitting it)
    rather than to send a null value.
    """
    base: dict[str, Any] = {
        "policy_name": "oss-pulse-ingest-failure",
        "state": "OPEN",
        "summary": "Hourly ingest failed for 2026-12-07T04",
        "resource_name": "projects/oss-pulse-dev/jobs/ingest-hourly",
        "started_at": _EPOCH,
        "url": "https://console.cloud.google.com/monitoring/alerting/incidents/abc",
    }
    for key, value in overrides.items():
        if value is None:
            # Sentinel: drop the key entirely to simulate Google omitting it.
            base.pop(key, None)
        else:
            base[key] = value
    return base


# -----------------------------------------------------------------------------
# reshape_alert_to_discord — happy paths
# -----------------------------------------------------------------------------


def test_reshape_open_incident_fully_populated() -> None:
    payload = {"incident": _incident()}
    out = reshape_alert_to_discord(payload)
    assert set(out.keys()) == {"content"}
    content = out["content"]
    assert isinstance(content, str)
    # Prefix + policy name in bold + state word, all on the first line.
    assert content.startswith("\U0001f6a8 **oss-pulse-ingest-failure** — OPEN")
    assert "Hourly ingest failed for 2026-12-07T04" in content
    assert "projects/oss-pulse-dev/jobs/ingest-hourly" in content
    assert _ISO in content
    incident_url = "https://console.cloud.google.com/monitoring/alerting/incidents/abc"
    assert incident_url in content


def test_reshape_closed_incident_uses_check_prefix() -> None:
    payload = {"incident": _incident(state="CLOSED")}
    out = reshape_alert_to_discord(payload)
    content = out["content"]
    # ✅ (U+2705) for CLOSED, not 🚨 (U+1F6A8).
    assert content.startswith("✅ **oss-pulse-ingest-failure** — CLOSED")
    assert "\U0001f6a8" not in content


def test_reshape_unknown_state_uses_question_prefix() -> None:
    payload = {"incident": _incident(state="PENDING")}
    out = reshape_alert_to_discord(payload)
    # ❓ (U+2753) for any state other than OPEN or CLOSED.
    assert out["content"].startswith("❓")


# -----------------------------------------------------------------------------
# reshape_alert_to_discord — missing-field fallbacks → "(unknown)"
# -----------------------------------------------------------------------------


def test_reshape_missing_policy_name_is_unknown() -> None:
    payload = {"incident": _incident(policy_name=None)}
    out = reshape_alert_to_discord(payload)
    # Policy name is in bold on the prefix line; "(unknown)" must appear.
    assert f"**{_UNKNOWN}**" in out["content"]


def test_reshape_missing_state_treated_as_unknown() -> None:
    payload = {"incident": _incident(state=None)}
    out = reshape_alert_to_discord(payload)
    content = out["content"]
    # Prefix is ❓ for unknown state; the literal state word is "(unknown)".
    assert content.startswith("❓")
    assert _UNKNOWN in content


def test_reshape_missing_summary_is_unknown() -> None:
    payload = {"incident": _incident(summary=None)}
    out = reshape_alert_to_discord(payload)
    assert _UNKNOWN in out["content"]


def test_reshape_missing_started_at_is_unknown() -> None:
    payload = {"incident": _incident(started_at=None)}
    out = reshape_alert_to_discord(payload)
    assert _UNKNOWN in out["content"]
    # And the real ISO must not appear.
    assert _ISO not in out["content"]


def test_reshape_missing_resource_name_is_unknown() -> None:
    payload = {"incident": _incident(resource_name=None)}
    out = reshape_alert_to_discord(payload)
    assert _UNKNOWN in out["content"]
    assert "projects/oss-pulse-dev" not in out["content"]


def test_reshape_missing_url_is_unknown() -> None:
    payload = {"incident": _incident(url=None)}
    out = reshape_alert_to_discord(payload)
    assert _UNKNOWN in out["content"]
    assert "https://console.cloud.google.com" not in out["content"]


def test_reshape_without_incident_wrapper_treats_payload_as_incident() -> None:
    """Docstring: "A missing ``incident`` key falls back to treating
    the whole payload as the incident." Google sends the fields at the
    top level during test-delivery.
    """
    flat = _incident()  # no "incident" wrapper
    out = reshape_alert_to_discord(flat)
    content = out["content"]
    assert content.startswith("\U0001f6a8 **oss-pulse-ingest-failure** — OPEN")
    assert _ISO in content


# -----------------------------------------------------------------------------
# reshape_alert_to_discord — malformed input (never raises)
# -----------------------------------------------------------------------------


def test_reshape_empty_dict_returns_all_unknown() -> None:
    out = reshape_alert_to_discord({})
    assert set(out.keys()) == {"content"}
    content = out["content"]
    # Prefix is ❓, policy bold-slot is "(unknown)", state word is "(unknown)".
    assert content.startswith("❓")
    assert f"**{_UNKNOWN}**" in content
    # At minimum one "(unknown)" per missing field: 5 extras beyond the policy.
    assert content.count(_UNKNOWN) >= 5


def test_reshape_incident_not_a_dict_returns_all_unknown() -> None:
    out = reshape_alert_to_discord({"incident": "not a dict"})
    content = out["content"]
    assert content.startswith("❓")
    assert f"**{_UNKNOWN}**" in content


def test_reshape_wrong_type_policy_name_is_coerced_to_str() -> None:
    """Shim policy: coerce scalars via ``str()`` rather than drop them.
    The operator still gets a message; losing information to
    "(unknown)" when Google sent *something* wastes signal.
    """
    payload = {"incident": _incident(policy_name=123)}
    out = reshape_alert_to_discord(payload)
    assert "**123**" in out["content"]


# -----------------------------------------------------------------------------
# reshape_alert_to_discord — truncation at Discord's 2000-char `content` limit
# -----------------------------------------------------------------------------


def test_reshape_truncates_content_at_discord_limit() -> None:
    """Docstring: "truncated to 1990 chars + '… (trunc)'".
    "… (trunc)" is 9 chars (ellipsis U+2026 is one code point) so the
    final length is 1990 + 9 = 1999, comfortably under 2000.
    """
    long_summary = "x" * 3000
    payload = {"incident": _incident(summary=long_summary)}
    out = reshape_alert_to_discord(payload)
    content = out["content"]
    assert _DISCORD_CONTENT_MAX == 2000  # sanity: module constant
    assert len(content) <= _DISCORD_CONTENT_MAX
    assert content.endswith("… (trunc)")


def test_reshape_does_not_truncate_short_content() -> None:
    payload = {"incident": _incident()}
    out = reshape_alert_to_discord(payload)
    assert not out["content"].endswith("… (trunc)")
    assert len(out["content"]) < _DISCORD_CONTENT_MAX


# -----------------------------------------------------------------------------
# _format_started_at (private; public function's correctness depends on it)
# -----------------------------------------------------------------------------


def test_format_started_at_int_epoch_renders_iso_utc() -> None:
    assert _format_started_at(_EPOCH) == _ISO


def test_format_started_at_string_epoch_renders_iso_utc() -> None:
    assert _format_started_at(str(_EPOCH)) == _ISO


@pytest.mark.parametrize(
    "bogus",
    [None, "not-a-number", {"k": "v"}, [], object(), True, False],
    ids=[
        "none",
        "non-numeric-string",
        "dict",
        "list",
        "object",
        "bool-true",
        "bool-false",
    ],
)
def test_format_started_at_non_numeric_returns_unknown(bogus: Any) -> None:
    # bool is a subclass of int in Python, so without an explicit
    # `isinstance(epoch, bool)` guard, `True` would render as epoch 1
    # ("1970-01-01T00:00:01+00:00") instead of "(unknown)". Lock the guard.
    assert _format_started_at(bogus) == _UNKNOWN


# -----------------------------------------------------------------------------
# reshape_alert_to_discord — non-dict top-level payload (never raises)
# -----------------------------------------------------------------------------


def test_reshape_non_dict_payload_returns_all_unknown() -> None:
    """Docstring promises "raises nothing" on malformed inputs. A
    non-dict top-level payload must not blow up on ``.get`` — the
    ``isinstance(alert_payload, dict)`` guard in ``_extract_incident``
    is what prevents it. Lock the guard: a non-dict in produces a
    routable ``{"content": ...}`` out.
    """
    out = reshape_alert_to_discord(None)  # type: ignore[arg-type]
    assert set(out.keys()) == {"content"}
    content = out["content"]
    assert content.startswith("❓")
    assert _UNKNOWN in content
