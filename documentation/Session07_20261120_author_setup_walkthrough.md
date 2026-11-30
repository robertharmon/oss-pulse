# Session 07 — Author Setup Walkthrough and ELI5 of the Gated Items

**Date:** 2026-11-20
**Status:** Paused mid-way through `docs/author_setup.md` Part 1. No code changes. A ground-up ELI5 of every author-gated item was delivered; **step 1.1** (both branch rulesets) was completed by the author in the GitHub UI. A quiz on the ELI5 topics is deferred to Session 08.
**Focus:** Give the author, from zero prior knowledge, enough context to work through `docs/author_setup.md` Parts 1–2 on his own time, and walk through the first steps interactively until he had to stop.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [ELI5 Walkthrough of Author-Gated Items](#3-eli5-walkthrough-of-author-gated-items)
4. [Interactive Part 1 Walkthrough](#4-interactive-part-1-walkthrough)
5. [What Was Completed vs. What Remains](#5-what-was-completed-vs-what-remains)
6. [Carry-Over Items from Session 06](#6-carry-over-items-from-session-06)
7. [ELI5 Topics This Session](#7-eli5-topics-this-session)
8. [Files Changed](#8-files-changed)

---

## 1. Overview

A discussion-only session. The author asked what the next steps for the
repo were, then asked for a ground-up explanation of the parts of M2 that
are gated on him (project creation, billing, IAM, branch rules), and then
to be walked through the unblock playbook one step at a time. He completed
step 1.1 of `docs/author_setup.md` — both GitHub branch rulesets
(`protect-main` tightened; `protect-build-agentic` created on the correct
target branch) — and paused before step 1.2. All other steps in Part 1
(bot Google account, bot GitHub account, agent-machine credential swap,
repo security settings) and Part 2 (dev GCP project and everything in it)
remain for the author to execute in his own time.

## 2. Motivation and Context

### Problem

Session 06 closed with roughly a month of agent work blocked on
`docs/author_setup.md` Parts 1–2. The author, who had been off the project
for a few days, needed to understand what was gated on him before he could
start. He explicitly asked for fundamentals — "no prior knowledge" —
because several of the gated items use concepts (Workload Identity
Federation, Pub/Sub triggers, GitHub Environments, branch protection
rulesets) that haven't come up in previous sessions.

### Approach

1. A brief **status pass** across the required-reading set to confirm M1
   was closed, M2 was author-blocked, and M3 ingest was the biggest
   unblocked chunk sitting behind the author's setup work.
2. An **ELI5 walkthrough** of every author-gated item, using the
   `~/.claude/context/ELI5_MODE.md` template (foundation → simple →
   complex → worked example). Written to be skimmable without prior
   project context.
3. A **sequenced playbook** — not a restatement of `author_setup.md`,
   but a reader-ordered version with what each step unblocks and where
   each sub-step runs (GitHub UI vs. Cloud Console vs. Cloud Shell vs.
   agent machine).
4. An **interactive step-by-step** of the first steps, with the author
   reporting each sub-step done before advancing.

### Prior Art

- **Session 06** produced the kill-switch code (PR #42) that Part 2 step
  2.6 deploys, and set up the agent definitions and lock hook that
  Part 1 complements.
- **Session 05** produced `docs/author_setup.md` itself; this session
  consumed it.

## 3. ELI5 Walkthrough of Author-Gated Items

Delivered as a single answer early in the session. The walkthrough covered
nine author-gated items, with first-principles introductions to each
concept before the project-specific application:

| Item | Concepts introduced |
|---|---|
| Create the two GCP projects (C1) | What a GCP project is; how it bounds billing and access |
| BigQuery scan quota (C2) | What BigQuery is; byte-priced queries; what a quota physically does |
| Bot Google + bot GitHub accounts (part of C10) | Why separate identities matter for a human + agent |
| Branch rules Part 1 (`protect-main`, `protect-build-agentic`) | What branches are; what rulesets enforce; bypass lists |
| `ci-alerts` GitHub Environment | What a GitHub Environment is; what webhooks are |
| Deploy and drill the kill switch (C9) | What "deploy" means; Pub/Sub trigger flow; what an incident drill is |
| Workload Identity Federation (WIF) | Why long-lived service-account keys are a liability; how short-lived federated tokens replace them |
| Making each verifier check "required" | The difference between a check *running* and being *required* for merge |
| Deny rules in `.claude/settings.json` | The mechanical seatbelt for the agent; why editing that file must itself be denied |

The core framing the author took away: **budget alerts send emails,
they do not cap spending — the kill switch is what physically caps it.**
That framing drove the sequenced playbook.

## 4. Interactive Part 1 Walkthrough

### Step 1.1 — Both branch rulesets (completed)

The author reported each sub-action of step 1.1 as done:

| Sub-action | Status |
|---|---|
| `protect-main` → "Require a pull request before merging, Required approvals: 1" | Already on |
| `protect-main` → "Require review from Code Owners" | Turned on |
| `protect-main` → Bypass list adds **Repository admin**, "For pull requests only" | Added |
| `protect-build-agentic` → ruleset created, targeting branch `build/agentic` | Done |

A small clarification was needed on *how* to target `build/agentic` in a
new ruleset: **Target branches → Add target → Include by pattern**, enter
the literal string `build/agentic` (no `refs/heads/` prefix, no
wildcards). The slash in `build/agentic` is a normal character in the
branch name, not a path separator.

For `protect-build-agentic`, the following guidance was given beyond the
raw `author_setup.md` text:

- **Required approvals = 0** (not 1). The bot's own PRs need to self-merge
  during the build-out; the gate is required status checks, not human
  approval. CODEOWNERS approval fires on the one final `build/agentic →
  main` PR, which is the review that actually matters.
- **Do not** tick "Require review from Code Owners" on this ruleset — same
  reason.
- **Bypass list empty** (not even admin). Nothing pushes to `build/agentic`
  directly, including the author by hand.

Verification command given (not yet run):

```bash
gh api repos/robertharmon/oss-pulse/rulesets --jq '.[] | {name, target, enforcement}'
```

Both rulesets should appear with `"enforcement": "active"`.

### Step 1.2 — Bot Google account (briefed, not started)

Full procedural guidance given: create in an incognito window at
`accounts.google.com/signup`, enable 2-Step Verification with an
authenticator app, and configure mail forwarding to the author's real
inbox so GitHub token-expiry warnings for the bot (classic PATs expire
every 90 days) actually reach a mailbox someone reads.

The author ended the session here.

## 5. What Was Completed vs. What Remains

### Completed this session

- `docs/author_setup.md` **§1.1** — both GitHub branch rulesets
  configured in the GitHub UI by the author.

### Remaining — Part 1 (GitHub side; no cloud resources yet)

- **§1.2** — Bot Google account: create, 2FA, mail forward.
- **§1.3** — Bot GitHub account: sign up, invite to repo as Write
  collaborator, create classic PAT with `repo` + `workflow` scopes,
  90-day expiry.
- **§1.3 steps 4–5** — Agent-machine credential swap: `gh auth logout`
  the author's login, clear Windows Credential Manager entries, sign in
  as the bot via `gh auth login --with-token`, keep `git config
  user.name`/`email` as the author (commits stay authored by Robert).
- **§1.4** — Repo security: private vulnerability reporting, Dependabot
  alerts, secret scanning + push protection, require actions pinned to
  SHA, create `ci-alerts` Environment (branches `main` and
  `build/agentic` only; `SLACK_WEBHOOK_URL` secret added later at C7).

### Remaining — Part 2 (dev GCP project; needs billing and Cloud Shell)

In order:

1. **§2.1** — Create `oss-pulse-dev-<yyyy>`, link billing account.
2. **§2.2** — Enable Pub/Sub API, create topic `osp-budget-dev`
   *before* the budget (the budget needs the topic to exist to publish
   to it).
3. **§2.3** — Budget: $2/month, email alerts at 50 % and 100 %, Pub/Sub
   notifications to `osp-budget-dev`.
4. **§2.4** — BigQuery quota: 10 GB (10,240 MiB) per day.
5. **§2.5** — Cloud Shell: create `osp-builder-dev` service account with
   `bigquery.dataEditor` + `bigquery.jobUser`; create
   `osp-raw-events-dev` bucket (us-central1, UBLA, 7-day lifecycle);
   grant bot Google account `iam.serviceAccountTokenCreator` on the SA.
   Bucket name may be taken (global namespace) — the author tells the
   agent the suffix picked.
6. **§2.6** — Kill switch: `./deploy.sh deploy ... simulate` + drill,
   then `./deploy.sh deploy ... live` + optional drill (watch billing
   unlink in Billing → Account management, then re-link).
7. **§2.7** — WIF for CI: create `osp-ci-dev` SA, workload-identity-pool
   `github` with provider `github-oidc` pinned to the repo's numeric ID
   (1406578436) and rejecting `pull_request_target`; grant
   `workloadIdentityUser` on the SA to the principalSet. Then two
   repository variables in GitHub: `GCP_DEV_WIF_PROVIDER` and
   `GCP_DEV_CI_SA`.
8. **§2.8** — Agent machine: install gcloud CLI, `gcloud auth login
   <bot-email>`, impersonate `osp-builder-dev`,
   `gcloud auth application-default login --impersonate-service-account=...`.
9. **§2.9** (optional) — Try setting
   `iam.serviceAccountKeyExpiryHours = 2160h`; report whether the dev
   project accepts the organization policy. Answer feeds back into
   `docs/security.md`.

### Downstream unblocks

Once Parts 1–2 are done:

- Lock-hook live check (carried over from Session 06) can run.
- D2 (hello-world dbt in CI against dev) unblocks.
- M3 ingest TDD unblocks with `s1_gharchive_hour_to_gcs_parquet.py` and
  `s2_gharchive_gcs_parquet_to_bq_raw.py` as the first stubs.
- Remaining B11 drills that need `protect-build-agentic` to have
  required checks can run; after each verifier is added as a required
  status check in the ruleset (author action), the drill PR proves the
  bot's merge is refused.

## 6. Carry-Over Items from Session 06

**Not addressed this session:**

- **Lock-hook live check** (memory `lock-hook-live-check`). Session 06
  merged `scripts/lock_paths_hook.py` (PR #41, audited #46) and the four
  agent definitions (PR #40) but did not verify them live. This session
  did not run the verification either — it remains the first action in
  Session 08 before any test-writer work. The system reminder listing of
  agent types in this session included `test-writer`, `reviewer`,
  `spec-reconstructor`, `red-team`, which resolves half the memory; the
  "does the hook actually deny a builder write under `tests/`" half is
  still untested.

## 7. ELI5 Topics This Session

Quiz deferred to Session 08 (author ended the session before documentation
time, so interactive grading isn't possible). The topics introduced this
session, which the quiz should cover:

1. GCP projects as billing-and-access boundaries.
2. Cloud billing fundamentals — why budget alerts are notifications, not
   caps.
3. BigQuery scan quotas — how byte-based pricing makes a daily scan limit
   different from a time or query-count limit.
4. Git branches as parallel lines of development.
5. Branch protection rulesets — including the distinction between
   requiring a check to *run* and requiring it to pass before merge.
6. Separate human vs. bot identities — why one person's work spans two
   accounts in a safe setup.
7. GitHub Environments — named secret boxes with approval rules.
8. Webhooks — a URL you POST to that triggers something on the other end.
9. "Deploying" a Cloud Function — source code → Cloud Build → Artifact
   Registry → live service.
10. Pub/Sub topics as event queues, and how a budget hitting a threshold
    publishes a message that triggers downstream automation.
11. Incident drills vs. real incidents — why rehearsing in a controlled
    setting matters.
12. Workload Identity Federation — short-lived federated tokens replacing
    long-lived service-account keys; how GCP trusts a signed claim from
    GitHub without seeing a password.
13. Required vs. advisory CI checks — the difference between a red
    check that blocks the merge button and one that only reports.
14. `.claude/settings.json` deny rules — mechanical constraints on what
    tools the agent may use, including the self-referential rule that
    the agent must not be able to edit the deny list.

See `documentation/quizzes/Quiz07_20261120_author_setup_fundamentals.md`
for the question drafts.

## 8. Files Changed

### Modified

*(none — discussion-only session)*

### Created

| File | Purpose |
|---|---|
| `documentation/Session07_20261120_author_setup_walkthrough.md` | This file |
| `documentation/quizzes/Quiz07_20261120_author_setup_fundamentals.md` | Deferred quiz on this session's ELI5 topics |

### External state changed (not in repo)

| Where | Change |
|---|---|
| GitHub ruleset `protect-main` | Required approvals set to 1; Code Owners review required; Repository admin added to bypass list (PRs only) |
| GitHub ruleset `protect-build-agentic` | Created; targets `build/agentic` by pattern; require PR (0 approvals); block force pushes; restrict deletions; empty bypass list |

---

## 9. Session 07 Postscript — ADR 0004

After the session doc above was written, the author asked whether the two
bot accounts (bot Google, bot GitHub) were part of the operational tool
or scaffolding for building it, and whether eliminating them was
defensible. The honest answer was: both bots are build-time scaffolding
with no role in the operational pipeline, and dropping both is defensible
— strictly stronger on the GCP side (no credential on the agent machine),
and bounded-cost on the GitHub side (~20–30 extra merge clicks across
M3–M7).

The author chose **Option B — drop both bots.** ADR 0004 was drafted and
accepted the same day:

- `docs/adr/0004-no-bot-identities-author-in-the-loop.md` — the new
  decision record, superseding ADR 0002 §2 and the bot-merge parts of
  §4. Everything else in ADR 0002 stands.
- `OPEN_LOOPS.md` — a cascade list of eleven doc edits across
  `author_setup.md`, `DECISIONS.md` §9, `CLAUDE.md`, `access_matrix.md`,
  `architecture.md` §7, `ways_of_working.md`, `FOUNDATION_BACKLOG.md`
  C10, `roadmap.md` M2, `QUESTIONS.md` Q1, ADR 0002 (banner), and the
  `agentic-buildout-plan` memory. Scoped to land as one PR into
  `build/agentic` at the start of Session 08 so the trackers don't
  drift.

### Updated "Remaining — Part 1"

Under ADR 0004, Part 1 collapses to:

- **§1.1** — done this session (both rulesets).
- **§1.2, §1.3** — **deleted.** No bot accounts.
- **§1.4** — rewritten. Only the repo-security actions (private
  vulnerability reporting, Dependabot alerts, secret scanning + push
  protection, require actions pinned to SHA, create `ci-alerts`
  environment) remain. These are done as the author.

### Updated "Remaining — Part 2"

Under ADR 0004:

- §2.1–§2.3, §2.6, §2.7, §2.9 — unchanged.
- **§2.2** — the `iam.serviceAccountTokenCreator` grant to the bot
  Google account is **deleted**. `osp-builder-dev` is still created
  (CI's WIF-mapped identity does not replace it; §2.5's `osp-ci-dev`
  is a separate CI-only SA, while `osp-builder-dev` is retained as the
  SA attached to the dev Cloud Run jobs for ingest and dbt during
  their first dev test runs). Clarify the role in the doc rewrite.
- **§2.4 (agent machine gcloud login)** — **deleted entirely.** The
  agent machine never logs into GCP. All GCP actions go through the
  author in Cloud Shell.

### Updated Session 08 opening sequence

1. Land the cascade PR from `OPEN_LOOPS.md` into `build/agentic`
   (author merges after review) so documentation drift is resolved on
   day one.
2. Grade the deferred quiz from
   `documentation/quizzes/Quiz07_20261120_author_setup_fundamentals.md`.
3. Verify the lock hook denies a builder write under `tests/` (the
   agent-type listing at the top of Session 07 confirmed all four
   subagent types are registered).
4. Resume `docs/author_setup.md` Part 1 §1.4 and Part 2 under the
   ADR-0004 shape, continuing as a guided walkthrough.
