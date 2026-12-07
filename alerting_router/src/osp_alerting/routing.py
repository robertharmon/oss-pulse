"""Pure Cloud Monitoring → Discord payload reshaping.

Reads:  one Cloud Monitoring alert payload (the JSON Google posts to
        a Pub/Sub notification channel — nested under `incident`).
Writes: nothing. Returns a Discord-webhook-ready dict.

Spec:
- docs/adr/0007-discord-alerts.md §Consequences — this is the shim
  that's needed because Monitoring sends Google's own JSON
  (`incident.policy_name`, `incident.state`, `incident.summary`,
  `incident.started_at`, `incident.resource_name`, `incident.url`)
  and Discord's webhook endpoint accepts `{"content": "<string>"}`.
- Google's own documented alert-payload shape under
  https://cloud.google.com/monitoring/support/notification-options.
- RUNBOOK §2 severity levels (the alert's message points the reader
  at RUNBOOK §3, not at the policy).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

# Discord's webhook `content` field has a 2000-char limit. We truncate
# with an ellipsis slightly under to leave room for formatting.
_DISCORD_CONTENT_MAX = 2000
_DISCORD_CONTENT_TRUNCATE_AT = 1990  # leaves 10 chars for "… (trunc)"

# Known Cloud Monitoring incident states. Open → 🚨; closed → ✅; any
# other value → ❓. Google documents just OPEN and CLOSED but future-
# proofing against a third value is cheap.
_OPEN = "OPEN"
_CLOSED = "CLOSED"

# What the reshape returns when an expected field is missing. Chosen
# over raising so one malformed alert doesn't take the router down —
# the operator still gets a message, just a less informative one.
_UNKNOWN = "(unknown)"


def reshape_alert_to_discord(alert_payload: dict[str, Any]) -> dict[str, str]:
    """Reshape one Cloud Monitoring alert payload into a Discord webhook body.

    Reads `alert_payload["incident"]` and extracts the five fields the
    Discord message cares about: `policy_name`, `state`, `summary`,
    `resource_name`, `started_at` (Unix epoch int), and `url`. Missing
    fields fall back to ``"(unknown)"``. A missing `incident` key
    falls back to treating the whole payload as the incident (Google
    occasionally sends the fields at the top level during testing).

    The output is always ``{"content": "<string>"}`` with:
    - ``🚨`` prefix when `state == "OPEN"`,
    - ``✅`` prefix when `state == "CLOSED"`,
    - ``❓`` for any other state value;
    - `policy_name` in bold, then a separator;
    - `summary` on its own line;
    - `resource_name`, ISO-8601 `started_at`, and `url` on
      labelled lines.

    If the resulting content exceeds Discord's 2000-char `content`
    limit, it's truncated to 1990 chars + ``"… (trunc)"``.

    Raises nothing. A malformed `alert_payload` (non-dict, or `incident`
    that isn't a dict either) returns a best-effort message with every
    field as ``"(unknown)"``; the caller still has a routable payload
    rather than an unhandled exception that would lose the alert.
    """
    incident = _extract_incident(alert_payload)

    state = _extract_str(incident, "state")
    prefix = _STATE_PREFIXES.get(state, _STATE_PREFIXES[None])

    policy_name = _extract_str(incident, "policy_name")
    summary = _extract_str(incident, "summary")
    resource_name = _extract_str(incident, "resource_name")
    url = _extract_str(incident, "url")
    started_at = _format_started_at(incident.get("started_at"))

    content = (
        f"{prefix} **{policy_name}** — {state}\n"
        f"{summary}\n"
        f"Resource: {resource_name}\n"
        f"Started: {started_at}\n"
        f"{url}"
    )

    if len(content) > _DISCORD_CONTENT_MAX:
        content = content[:_DISCORD_CONTENT_TRUNCATE_AT] + "… (trunc)"

    return {"content": content}


# Emoji prefixes by state. None key covers both "state missing" and
# "state value not in the OPEN/CLOSED set"; both render ❓ (U+2753).
_STATE_PREFIXES: dict[str | None, str] = {
    _OPEN: "\U0001f6a8",  # 🚨
    _CLOSED: "✅",  # ✅
    None: "❓",  # ❓
}


def _extract_incident(alert_payload: Any) -> dict[str, Any]:
    """Return the dict to read incident fields from.

    Two branches:
    - **Non-dict payload** (e.g. ``None``, a string) → empty dict, and
      every field extracted downstream falls back to ``_UNKNOWN``.
    - **Dict payload** → use ``payload["incident"]`` if it's a dict;
      otherwise (missing key, ``incident: null``, ``incident: []``, or
      any other non-dict value) fall through and use ``payload`` itself
      as the incident. The fallback covers Google's "fields at the top
      level during test delivery" case, and makes the rest of the
      reshape find ``None`` on every key when the value really is
      malformed — which the ``_extract_str`` / ``_format_started_at``
      helpers already map to ``_UNKNOWN``.
    """
    if not isinstance(alert_payload, dict):
        return {}
    incident = alert_payload.get("incident")
    if isinstance(incident, dict):
        return incident
    return alert_payload


def _extract_str(incident: dict[str, Any], key: str) -> str:
    """Return ``incident[key]`` as a string, or ``_UNKNOWN`` if missing.

    Coerces scalars via ``str()``: Google sometimes sends unexpected
    types during testing, and dropping information to ``(unknown)``
    when the alert actually carried something wastes signal
    (ADR 0007 §Consequences — "shim keeps the operator informed").
    """
    value = incident.get(key)
    if value is None:
        return _UNKNOWN
    return str(value)


def _format_started_at(epoch: Any) -> str:
    """Format a Unix epoch int or string as ISO 8601 UTC.

    Returns ``"(unknown)"`` for anything else. Separated so
    ``reshape_alert_to_discord`` stays readable; not part of the
    module's public surface.
    """
    if isinstance(epoch, bool):
        # ``bool`` is an ``int`` subclass; True/False are nonsense here.
        return _UNKNOWN
    if isinstance(epoch, int):
        try:
            return datetime.fromtimestamp(epoch, tz=UTC).isoformat()
        except (OverflowError, OSError, ValueError):
            return _UNKNOWN
    if isinstance(epoch, str):
        try:
            return datetime.fromtimestamp(int(epoch), tz=UTC).isoformat()
        except (OverflowError, OSError, ValueError):
            return _UNKNOWN
    return _UNKNOWN
