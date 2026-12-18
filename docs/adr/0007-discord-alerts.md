# ADR 0007 — Discord webhooks instead of Slack for alert delivery

> **Status:** Accepted — cascade applied 2026-12-07 (S14); Terraform
> alert policy + `alerting_router/` package landed in dev. Prod
> webhook secret value + CI → Discord smoke test ride with cutover.
> **Date:** 2026-12-07
> **Authors:** Robert Harmon
> **Amends:** [`DECISIONS.md`](../../DECISIONS.md) §11 ("Slack webhook
> alerts are the ceiling"); downstream cascades listed in §Follow-ups.

## Context

The project's alert destination has been Slack since
[ADR 0001](0001-tech-stack.md) named "Cloud Logging + Slack webhook"
as the observability layer and `DECISIONS.md` §11 scoped it as the
ceiling ("No PagerDuty-style on-call — Slack webhook alerts are the
ceiling"). The design has since referenced Slack across the
operating docs, the README, `CLAUDE.md`, `FOUNDATION_BACKLOG.md`,
the roadmap, the runbook, `terraform/secrets.tf`
(`osp_slack_webhook_url`), and the `ci-alerts` GitHub Actions
environment's `SLACK_WEBHOOK_URL` secret — the cascade reaches every
file in the §Follow-ups list.

**What isn't live yet:** no webhook URL has been generated, no Slack
channel or notification channel exists, the Terraform secret shell has
no version, and no CI-alert workflow has fired. The Slack dependency is
entirely in docs and in one empty Terraform resource.

**Why this comes up now:** the author uses Discord more than Slack in
practice and is likelier to see an alert there. The timing is cheap —
the alerting path is designed, documented, and scaffolded, but not
executed. Later is worse (a populated Slack webhook, a created
notification channel, and a GitHub Actions secret all have to be
unwound).

## Decision

**Replace Slack with Discord as the alert destination for every path
Slack serves today.** Routing, severity levels, and the runbook flow
stay identical; only the webhook's host and payload shape change.

Specifically:

- Prod Cloud Logging log-based alert policy → **Discord webhook** (via
  a tiny Cloud Run transformer function; see §Consequences).
- CI failures on `main` / `build/agentic` → **Discord webhook** (GitHub
  Actions environment `ci-alerts`, secret renamed
  `DISCORD_WEBHOOK_URL`).
- Record copy of the Discord webhook in Secret Manager:
  **`osp_discord_webhook_url`** (replaces `osp_slack_webhook_url`).

Nothing else changes:

- Alert severity levels (`RUNBOOK.md` §2) stay as written.
- The runbook procedures (§3.1–§3.6) stay as written, with
  "Slack channel" → "Discord channel" wording.
- Cost model §6's "no identity reads it programmatically" note on the
  webhook secret still holds — the notification channel still gets the
  value by hand, and the agent still has no `secretAccessor` grant on
  it.
- DECISIONS §11's scope boundary stays: Discord webhook alerts are the
  ceiling (no PagerDuty-style on-call). Only the brand changes.

## Alternatives considered

- **Stay on Slack.** Zero cascade cost, slightly stronger
  portfolio-narrative signal (Slack reads as "professional
  data-engineering shop"; Discord reads as "community / indie"). Rejected
  because the author's inbox discipline makes Slack alerts less likely to
  be seen, which is the one job an alert has. The narrative signal is
  mild and dominated by the architecture, not the brand of the
  notification channel.
- **Email-only alerts** (drop the webhook layer entirely). Simplest
  design, free. Rejected because email alerts for pipeline failures sit
  in the same inbox as everything else and get missed — exactly the
  problem Slack was supposed to solve, and that Discord now solves
  better.
- **Pub/Sub → third-party router (Zapier, IFTTT, PipeDream)** that
  understands Discord's payload shape without writing a function.
  Rejected because it adds an external dependency outside GCP whose
  availability can't be tied to the project's SLA posture, and because
  the transformer function is ~30 lines of code the project owns.

## Consequences

**Positive:**

- **Alerts land where the author actually looks.** The whole point.
- **Timing is cheap.** Nothing live breaks because nothing live exists
  yet — this is a rename + a one-function-at-M7 addition. Later is
  strictly more expensive.
- **CI → Discord is simpler than CI → Slack.** Discord accepts
  `{"content": "<string>"}`; a single `curl -X POST` in the workflow
  step, no Slack-block-kit payloads.

**Negative / cost:**

- **A transformer function must land at M7.** Cloud Logging's webhook
  notification channel sends Google's own JSON (`incident`, `policy_name`,
  `documentation`, etc.). Slack accepts that shape well enough to render;
  Discord rejects anything that isn't `{"content": "<string>"}` and
  friends. The path is: Cloud Monitoring alert policy → Pub/Sub topic →
  small Cloud Run function (reshape to Discord's schema) → Discord
  webhook. ~30 lines of Python + ~15 lines of Terraform, same shape as
  the kill-switch function. Lands with the rest of alerting at M7, not
  now.
- **Docs cascade across eight files.** Called out in §Follow-ups.
  Mechanical; no decisions re-opened.
- **Free-tier is the same, but there's one more Cloud Run function in
  the fleet.** Adds a trivial amount to the "Cloud Run invocations"
  tally in cost_model §6 (at ≤ 4 alerts per month, immaterial).

**Neutral but worth noting:**

- **Portfolio narrative.** "Cloud Logging → Pub/Sub → Cloud Run → Discord
  webhook" is honest about the shim; it also happens to showcase one
  more Cloud Run usage pattern (event-driven). Readable either way.
- **Rate limit.** Discord's per-webhook limit is 30 messages/minute,
  orders of magnitude above anything the pipeline would emit.
- **No change to the kill switch's budget-email path.** That one uses
  Google's budget-email notifications (not a webhook), so it stays as
  it is.

## Follow-ups to apply after approval

Not part of this ADR's PR; land as a single cascade PR plus one M7 code
PR.

**Cascade PR (docs + Terraform rename + CI secret rename):**

- **`CLAUDE.md`** §Workflow conventions — "non-Slack alerting" scope
  pointer.
- **`README.md`** — the one-pager intro's "Cloud Logging, Slack
  alerts" line.
- **`DECISIONS.md`** §5 secrets table and §11 scope ("Slack webhook
  alerts are the ceiling" → Discord).
- **`FOUNDATION_BACKLOG.md`** — C5/C7/C8 items that name "Slack
  webhook" or "CI → Slack".
- **`docs/roadmap.md`** — M7 deliverable rows that name Slack
  channel / CI → Slack.
- **`docs/architecture.md`** §2 cross-cutting Alerting block, §3
  component responsibilities table rows (Secret Manager +
  Cloud Logging), and §6 Failure boundaries table (every
  "→ Slack" cell).
- **`docs/access_matrix.md`** §4.2 "Not granted, on purpose" bullet
  (`osp_slack_webhook_url` → `osp_discord_webhook_url`).
- **`docs/cost_model.md`** §6 Secret Manager row.
- **`docs/security.md`** §3 credential inventory row.
- **`RUNBOOK.md`** §1 alert routing table and §3.4 secret-rotation
  procedure.
- **`docs/author_setup.md`** — Slack channel creation step →
  Discord webhook creation step.
- **`terraform/secrets.tf`** — rename `google_secret_manager_secret`
  resource and `secret_id`.
- **`.github/workflows/*.yml`** — `SLACK_WEBHOOK_URL` →
  `DISCORD_WEBHOOK_URL` secret name and the workflow step that posts
  to it.
- **GitHub Actions `ci-alerts` environment secret** — author
  re-creates the secret under the new name (can't do it in Terraform,
  it's a GitHub setting).
- **ADR 0001** stack row stays as is (historical record of the
  original decision); this ADR's `Amends:` header is where the
  amendment is recorded.
- **This ADR 0007** — status `Proposed` → `Accepted` on merge.

Historical artifacts — session docs, DECISION_LOG entries, and any
quizzes — stay as-is; they're records of what was true at the time.

**M7 code PR (not in this ADR's cascade):**

- The `alerting_router/` Cloud Run function (reshape Google's alert
  JSON to Discord's `{"content": "..."}`), its Pub/Sub topic, its
  Terraform, its own SA with `pubsub.subscriber`, and the Cloud
  Monitoring notification channel pointed at the Pub/Sub topic.

## Review date

At cutover, with the first real alert fired end-to-end. Revisit earlier
if:

- Discord rate-limits a reasonable alert burst (unlikely at our
  volume).
- The transformer function materially outgrows ~30 lines.

## References

- [ADR 0001](0001-tech-stack.md) — named "Slack webhook" in the stack;
  this ADR amends that layer only.
- [`DECISIONS.md`](../../DECISIONS.md) §5 (secrets), §11 (scope
  boundaries).
- [`docs/security.md`](../security.md) §3 — credential inventory.
- [`RUNBOOK.md`](../../RUNBOOK.md) §1, §3.4 — alert routing and
  rotation.
- Discord: [Execute Webhook](https://discord.com/developers/docs/resources/webhook#execute-webhook)
  payload shape.
- Google Cloud: [Cloud Monitoring webhook notification channels](https://cloud.google.com/monitoring/support/notification-options#webhooks).
