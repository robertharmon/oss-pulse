# ADR 0005 — Use the author's existing Google account instead of a dedicated project account

> **Status:** Accepted
> **Date:** 2026-12-01
> **Authors:** Robert Harmon
> **Amends:** [`DECISIONS.md`](../../DECISIONS.md) §1 — "Dedicated Google account used only for this project (not personal Gmail)."

## Context

DECISIONS §1 originally required a Google account dedicated to oss-pulse,
separate from the author's personal Gmail. The stated reasons were to
separate billing, IAM, and audit trails from any real-identity account.

On 2026-12-01, mid-way through executing
[`author_setup.md`](../author_setup.md) Part 2, the author attempted to
create the dedicated account. Google's new-account signup refused the
author's phone number with its per-number usage limit — an anti-abuse
mechanism whose reset timing is deliberately undocumented and ranges
from "a few weeks" to "several months" in reported experience. No
alternate phone number (Google Voice, family line, second cell) was
available in this session.

The practical options were:

- **Use the existing personal Google account.** Breaks the "dedicated
  account" rule but preserves every other safety mechanism (project-level
  isolation, kill switch, quotas, dataset expiration, ADR 0004's
  no-`gcloud`-on-agent-machine posture).
- **Wait indefinitely** for the phone-number limit to reset. Blocks all
  pipeline work on an undefined timeline.
- **Google Workspace with a custom domain.** ~$6/month Workspace
  Business Starter + annual domain cost. Breaks the $0/month target
  from DECISIONS §1 before the pipeline has executed its first ingest.

## Decision

The author's existing Google account (`RobertHarmon0@gmail.com`) is used
for the oss-pulse GCP projects, both dev and prod. DECISIONS §1 is
amended to note this deviation and point to this ADR.

Every project-level safety mechanism from DECISIONS §1 and ADR 0002
remains in force unchanged: separate dev and prod projects, billing kill
switch on each, BigQuery query quota, 7-day dev dataset/bucket
expiration, and the serverless-and-free service preference.

ADR 0004's isolation posture is unchanged: the agent machine still holds
no `gcloud` login, the author still runs every GCP command in Cloud
Shell as himself.

## Alternatives considered

- **Wait for Google's phone-number limit to reset.** Zero cost and
  preserves the original decision. Rejected because the timeline is
  opaque — reports range from weeks to months — and this project has
  already been delayed by the agentic-build-out setup; adding another
  indeterminate wait would stall M3 indefinitely.
- **Google Workspace with a custom domain.** ~$6/month Workspace +
  ~$12/year domain. Gets a dedicated identity that doesn't need phone
  verification. Rejected because it breaks the $0/month target that is a
  foundational constraint of the project (DECISIONS §1, ADR 0001).
- **Borrow a family member's phone for verification.** Technically
  possible. Rejected because it creates account-recovery entanglement
  with someone whose Google account the author doesn't control — a
  worse situation than account-sharing, since recovery could happen
  without the author's knowledge.

## Consequences

**Positive:**

- M3 pipeline work is unblocked today instead of on an indeterminate
  future date.
- The $0/month target is preserved.
- Project-level isolation — the strongest part of the DECISIONS §1
  posture — is unchanged. The kill switch, quotas, and expirations are
  all per-project and still fire the same way.

**Negative / cost:**

- Billing invoices and Cloud Audit Logs now mix the author's personal
  activity (any other GCP projects on this account) with oss-pulse
  activity. Forensic analysis of an incident has to filter by project
  ID to separate concerns; it's not impossible, just noisier.
- If the author's primary Google password or 2SV is compromised, every
  GCP project on that account is at risk, not just oss-pulse. The
  original dedicated-account design limited that blast radius; this
  one doesn't. Mitigation: a password manager and hardware 2SV on the
  author's primary account, which already exist.
- The dedicated-account posture was a small portfolio-story signal of
  "treats projects like a professional team would." Losing it is a
  minor narrative cost. The kill switch and the ADR 0002/0004 isolation
  story carry most of that signal anyway.

**Neutral but worth noting:**

- Every downstream document that referenced "the author's dedicated
  Google account" continues to make sense if read as "the author's
  Google account for this project." No cascade rewrite is required
  beyond DECISIONS §1.
- If a dedicated account becomes available later (phone-number reset,
  a workable alternate verification path), migrating to it would require
  creating new GCP projects under the new account and re-running the
  cutover. It's not a simple account-swap because project ownership can
  only be transferred under an organization, which personal accounts
  don't have. Weigh that cost at the next review.

## Review date

Revisit at cutover, or earlier if any of:

- A workable path to a dedicated account appears (reset, alternate
  verification).
- A security incident that would have been bounded differently by a
  dedicated account occurs.
- The project outgrows a personal Google account's limits (quotas,
  support tier) — unlikely at $0/month, but possible.

## References

- [`DECISIONS.md`](../../DECISIONS.md) §1 — the posture this amends.
- [ADR 0002](0002-agentic-build-out-and-isolated-dev.md) §1 — project
  isolation and spending guards, all preserved under this ADR.
- [ADR 0004](0004-no-bot-identities-author-in-the-loop.md) — agent
  machine posture, unchanged by this ADR.
- Session 09 doc (`documentation/Session09_20261201_*.md`) — the
  session during which Google's phone-number limit was hit.
