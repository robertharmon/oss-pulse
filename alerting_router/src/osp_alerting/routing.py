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
    raise NotImplementedError


def _format_started_at(epoch: Any) -> str:
    """Format a Unix epoch int or string as ISO 8601 UTC.

    Returns ``"(unknown)"`` for anything else. Separated so
    ``reshape_alert_to_discord`` stays readable; not part of the
    module's public surface.
    """
    raise NotImplementedError
