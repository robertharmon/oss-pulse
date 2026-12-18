# Session 35 — M7 Deploy And Alerting Wiring

**Date:** 2026-12-18
**Status:** Complete
**Focus:** Close the two agent-actionable M7 bullets. PR #216 lands `.github/workflows/deploy.yml` — three `gcloud run jobs deploy --source` steps gated by the `prod-deploy` GitHub Environment. PR #217 lands `.github/workflows/ci-alerts.yml` — a `workflow_dispatch`-only Discord webhook smoke test that validates the alerting payload shape without needing the full GCP alert chain.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [PR #216 — Deploy workflow](#3-pr-216--deploy-workflow)
4. [PR #217 — ci-alerts smoke test](#4-pr-217--ci-alerts-smoke-test)
5. [Trackers updated](#5-trackers-updated)
6. [Learnings](#6-learnings)
7. [Files Changed](#7-files-changed)

---

## 1. Overview

Session 35 closed the two agent-actionable M7 bullets. PR #216 lands `.github/workflows/deploy.yml` — the deploy workflow referenced in DECISIONS §10 and ADRs 0003 / 0006, three sequential `gcloud run jobs deploy --source` steps gated by the `prod-deploy` GitHub Environment. PR #217 lands `.github/workflows/ci-alerts.yml` — a `workflow_dispatch`-only smoke test that posts the router's output shape (`{"content": "<msg>"}`) to the Discord webhook and fails if HTTP status isn't 204. Both workflows stay dormant until cutover-time setup (prod GitHub vars for deploy, `DISCORD_WEBHOOK_URL` secret for ci-alerts); the agent-side authoring is complete and reviewed, so cutover-session work is reduced to populating secrets/vars and running the smoke test once.

## 2. Motivation and Context

### Problem

Before S35 the only remaining agent-side M7 bullets were the two workflow files:
- **Deploy workflow (`[ ]`)**: roadmap M7 said "Deploys both Cloud Run jobs from `main` through `prod-deploy`, with `--source`. **Not yet written** — only `ci.yml` exists under `.github/workflows/`." The cutover runbook already documented the exact gcloud commands; what was missing was the CI wrapper so cutover isn't a 3-command local script.
- **Alerting smoke test (`[~]`)**: M7 Alerting note said "Still open: webhook secret shell population + CI → Discord smoke test via `ci-alerts`." Secret population is author-side; smoke test is agent-side.

Both are low-risk writes once the specs are already locked. The specs were: DECISIONS §10 for deploy, ADR 0007 + `alerting_router/src/osp_alerting/routing.py` for the payload shape.

### Approach

Two single-PR drops. No test-writer subagent for either (workflow files aren't Python tests; the `workflow-policy` CI verifier covers the security invariants — SHA-pinning, no `pull_request_target`, top-level `permissions:`).

### Prior Art

- **Session 10 (PRs ~#30–#40):** landed `ci.yml` with the first SHA-pinning posture and the `workflow-policy` verifier. This session's two workflows copy that posture verbatim.
- **Session 14 (PRs #91–#98):** landed the IAM bindings that make the `prod-deploy` SA (`osp-deploy-prod`) work: `run.sourceDeveloper` + `serviceusage.serviceUsageConsumer` on the project, plus `serviceAccountUser` on each runtime SA.
- **Session 17 (PR #119):** the `alerting_router` package with the canonical Discord payload shape `{"content": "<string>"}` — the ci-alerts smoke test mirrors this format.

## 3. PR #216 — Deploy workflow

### Shape

- **Triggers:** push to `main` with paths touching `ingest/**`, `dbt/**`, `language_lookup/**`, `pyproject.toml`, `uv.lock`, or `.github/workflows/deploy.yml`; plus `workflow_dispatch`.
- **Environment:** `prod-deploy` — author is a required reviewer, deployment limited to `main` per access matrix §2.
- **Auth:** WIF via `google-github-actions/auth`, no key files.
- **Steps:** one job, three sequential `gcloud run jobs deploy --source` steps (ingest / dbt / language). Single environment-gate approval covers the full deploy.
- **concurrency:** group `deploy` with `cancel-in-progress: false` — never cancel an in-flight deploy mid-way through the three gcloud calls. A new push queues behind.

### Action pins

- `actions/checkout@3d3c42e5...` (v7.0.1) — matches ci.yml / ci-dbt.yml
- `google-github-actions/auth@7c6bc770...` (v3.0.0) — matches ci-dbt.yml
- `google-github-actions/setup-gcloud@e427ad8a...` (v2.2.1) — new to the repo; looked up via `gh api repos/google-github-actions/setup-gcloud/git/refs/tags`

### Required cutover-time GitHub vars

Named in the roadmap note; set-at-cutover by the author, same way the prod project ID itself gets set:

- `GCP_PROD_WIF_PROVIDER`
- `GCP_PROD_DEPLOY_SA`
- `GCP_PROD_PROJECT`
- `GCP_PROD_REGION`

### Why one job, not a matrix

A matrix strategy over the three jobs would create three parallel jobs, each referencing the `prod-deploy` environment — which would trigger three separate author-approval prompts. Sequential steps in a single job need one approval and keep the log flow readable. Either-fails-all-fail is actually the preferred behavior here since a partial deploy state is more confusing than a clean rollback.

### Decision: workflow starts dormant

The workflow is live on `build/agentic` immediately after merge, but will not fire until cutover because:
1. The `paths` trigger needs a push to `main` that touches `ingest/**` / `dbt/**` / `language_lookup/**` — and until the merge-to-main at cutover, no such push exists on main.
2. The author can manually invoke via `workflow_dispatch` at cutover without any push.

So this PR adds a capability, not an active deploy.

## 4. PR #217 — ci-alerts smoke test

### Shape

- **Trigger:** `workflow_dispatch` only, with optional custom message input (defaults to a self-identifying `oss-pulse ci-alerts smoke test — <run URL>`).
- **Environment:** `ci-alerts` — deployment branches `main` + `build/agentic` per docs/author_setup.md §1.4 step 5. Author has `DISCORD_WEBHOOK_URL` as the env secret.
- **Permissions:** `contents: read` only. No cloud auth, no checkout content writes.
- **Steps:** one step. Build payload with `python3 -c json.dumps` to escape the message safely; `curl -X POST` to `$DISCORD_WEBHOOK_URL` with `Content-Type: application/json`; capture HTTP status; fail if not `204` (Discord's success code).

### Why this tests what matters

The full GCP alert chain is Cloud Logging ERROR → log-based metric → alert policy → Pub/Sub notification channel → router Cloud Run function → Discord webhook. This smoke test bypasses everything except the final Discord POST. That's deliberate: the webhook-side rejection modes (URL rotated, channel deleted, Discord rate-limiting, payload format wrong) are the only failures this test can catch, and they're the failures that aren't covered by the Terraform-managed GCP resources (which land with `terraform apply` at cutover).

Because the payload format matches the router's output exactly (`{"content": "<msg>"}` — `alerting_router/src/osp_alerting/routing.py`), a smoke-test success is also a Discord-side format check for what prod alerts will look like.

### No external actions

The workflow runs entirely in the runner's default shell — no `actions/checkout` (no repo content needed), no gcloud, no uv. Nothing to SHA-pin beyond the Ubuntu runner itself.

### Why `workflow_dispatch`-only (not cron)

Considered a weekly liveness cron. Decided against:
- Each firing puts a message in the Discord channel, which costs attention over time.
- Webhook expiration isn't a routine event — Discord doesn't rotate webhook URLs automatically.
- Author can re-run manually before cutover if long gaps develop.

Can be added later if needed (cron trigger, one line).

## 5. Trackers updated

Per the CLAUDE.md session-end tracker rule, both PRs updated the relevant trackers in-session, not at session-doc time:

- **`docs/roadmap.md`** —
  - M7 Deploy workflow: `[ ]` → `[~]`; cites deploy.yml landing + the 4 required cutover vars.
  - M7 Alerting: still `[~]`; "Still open" clause narrowed from "webhook secret shell population + CI → Discord smoke test via ci-alerts" to just "author populates DISCORD_WEBHOOK_URL + runs the smoke test once."
- **`FOUNDATION_BACKLOG.md`** —
  - C8: `[ ]` → `[~]`; author runs the smoke test once post-population to flip to `[x]`.

No OPEN_LOOPS items closed by this session; no new items added. No QUESTIONS answered. No ADR status changes (ADR 0003 and ADR 0007 were already Accepted; their deploy / alerting surfaces are being implemented, which is their intended fate, not a status change).

## 6. Learnings

1. **Writing the workflow file ≠ running it.** Both deploy.yml and ci-alerts.yml will land green on merge but stay dormant until author-side setup (prod GitHub vars, Discord webhook secret population). That's fine — the agent-side authoring and review are complete, and cutover work is reduced to secret-population plus one smoke-test invocation.

2. **Payload format via route-shared literal.** The ci-alerts smoke test posts `{"content": "<msg>"}` — the literal string shape of `alerting_router/src/osp_alerting/routing.py`'s output. If the router's shape ever changes (ADR amendment, Discord API change), the smoke test keeps asserting the old shape. Trade-off: the smoke test is deliberately a one-way validator; it doesn't import from `alerting_router/` so it has zero Python/dep requirements and runs in the default shell. The one-way coupling is a feature, not a bug — the author catches a real router change at Discord-side review time, not at smoke-test time.

3. **One-job-sequential-steps beats matrix for environment-gated deploys.** Matrix would create three jobs each needing its own approval. Sequential steps in one job need one approval. Easy choice once stated.

4. **Session ran clean.** Two workflow files, two PRs, both green on first push. No mock_provider, no latent bugs, no transient infra flakes. The M7 bullets are small compared to the S33/S34 terraform-test lift.

## 7. Files Changed

### Created

| File | Purpose |
|---|---|
| `.github/workflows/deploy.yml` | Prod Cloud Run jobs deploy workflow (PR #216). |
| `.github/workflows/ci-alerts.yml` | Discord webhook smoke test workflow (PR #217). |

### Modified

| File | Change |
|---|---|
| `docs/roadmap.md` | M7 Deploy workflow bullet `[ ]` → `[~]`; M7 Alerting "Still open" clause narrowed to just author-side setup. |
| `FOUNDATION_BACKLOG.md` | C8 bullet `[ ]` → `[~]`; author runs smoke test once post-population to flip to `[x]`. |

### What's left after S35

Agent-actionable:
- **M7 final red-team round** (`[~]`) — plan drafted S17 PR #119 (~14 attempts across six boundaries); better as a dedicated red-team session.
- **OPEN_LOOP item 5** (contract-schema diff §5.1 + §5.2) — non-urgent; needs doc rewrite + parser extension.
- **OPEN_LOOP item 6** (mypy pre-commit) — author needs to pick one of three options first.

Author-side:
- Populate `DISCORD_WEBHOOK_URL` in the `ci-alerts` environment; run the smoke test once; flip C8 and M7 Alerting trackers.
- Populate the 4 `GCP_PROD_*` GitHub vars at cutover; first deploy fires.
- M7 "Merge and cutover" + v1 tag.
