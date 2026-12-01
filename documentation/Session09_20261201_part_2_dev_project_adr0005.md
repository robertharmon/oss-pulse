# Session 09 — Author Setup Part 2 and ADR 0005 (Personal Google Account)

**Date:** 2026-12-01
**Status:** Complete. Three PRs merged into `build/agentic` (#50 drill-wording + M2 B11 scope move; #52 ADR 0005; #53 Session 09 findings cascade). Dev GCP project `oss-pulse-dev-2026` exists with billing linked, $2 budget wired to Pub/Sub, 10.24 GiB/day BigQuery quota, kill switch live-drilled, and WIF-authenticated CI access verified end-to-end. Author Setup Part 2 is fully done and M3 pipeline work is unblocked.
**Focus:** Finish the ADR 0004 cascade tail in the M2 B11 drill plan; execute `docs/author_setup.md` Part 2 (§§2.1–2.3, §2.5) interactively; fold the four findings surfaced during execution into the operating docs; record the "use existing personal Google account" decision as ADR 0005.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [M2 B11 Cascade Tail (PR #50)](#3-m2-b11-cascade-tail-pr-50)
4. [Author Setup Part 2 Execution](#4-author-setup-part-2-execution)
5. [ADR 0005 — Personal Google Account (PR #52)](#5-adr-0005--personal-google-account-pr-52)
6. [Session 09 Findings Cascade (PR #53)](#6-session-09-findings-cascade-pr-53)
7. [Deferred Items](#7-deferred-items)
8. [Files Changed](#8-files-changed)
9. [External State Changed (Not in Repo)](#9-external-state-changed-not-in-repo)

---

## 1. Overview

Four pieces of work, done in one continuous session:

1. **PR #50 — M2 B11 cascade tail.** Caught during next-step planning: two pockets of ADR 0004 drift that Session 08 missed (drill wording still named a nonexistent bot), plus four M2 B11 verifier bullets whose target files don't exist yet (dbt `schema.yml`, `terraform/**`). Terminology fixed; four bullets moved to M4 and M5 where their targets land.
2. **Author Setup Part 2 execution.** Dev GCP project created, billing linked, $2 budget wired to Pub/Sub topic `osp-budget-dev`, BigQuery query quota set at 10.24 GiB/day, `osp-builder-dev` service account with BigQuery roles, `osp-raw-events-dev` bucket with 7-day lifecycle, billing kill switch deployed live and drilled (billing unlinked, then re-linked), `osp-ci-dev` service account with Workload Identity Federation for GitHub Actions. End-to-end WIF proof ran as temporary PR #51 (`chore/wif-drill`), green, then closed without merging and branch deleted.
3. **PR #52 — ADR 0005.** Google's per-phone-number signup limit blocked creating a dedicated account mid-way through Part 2. The author's existing Google account (`RobertHarmon0@gmail.com`) is now used. DECISIONS §1 amended with a pointer at the top and a change-log entry. Every project-level safety mechanism from the original posture is preserved.
4. **PR #53 — Findings cascade.** Three Console-UI changes and one `deploy.sh` gap surfaced during Part 2 execution, folded back into `OPEN_LOOPS.md`, `docs/author_setup.md` and `docs/security.md`.

No ELI5 topics came up during the session, so no quiz was created.

## 2. Motivation and Context

Session 08 closed Author Setup Part 1 and landed the ADR 0004 cascade as PR #48. Part 2 (the dev GCP project) was the explicit gate for M3 ingest work: without a dev project, builder-side BigQuery, dbt dry-runs, and CI dbt jobs all sit idle. The roadmap §3 window "by 2026-12-18" for M2 completion and M3 kickoff hinged on Part 2 being done promptly.

Two pockets of ADR 0004 drift were also still open from Session 08:

- `docs/roadmap.md` line 148 still said "the bot's attempt to merge the drill PR is refused."
- `docs/ways_of_working.md` §3.3 still said "show that the bot can't merge the drill PR."

Both referred to the bot GitHub account that ADR 0004 eliminated. A quick cleanup PR (#50) landed those at the start of the session, alongside a second finding caught in the same pass: four M2 B11 verifier bullets whose target files don't exist in the repo yet. Writing a scanner for files that don't exist is dead code; the bullets were moved to M4 and M5 where their targets land.

With planning cleaned up, the rest of the session was a single long walk through Part 2. Four findings emerged during execution and were cascaded into the docs at the end.

## 3. M2 B11 Cascade Tail (PR #50)

### 3.1 Scope

Two drift fixes, one PR, framing: "finish the ADR 0004 cascade tail in the B11 drill plan." Both touched `docs/roadmap.md`; the terminology fix also touched `docs/ways_of_working.md`.

### 3.2 Terminology fix

- `docs/roadmap.md` M2 B11 "Done when" line: `"the bot's attempt to merge the drill PR is refused"` → `"the drill PR can't be merged while that check is red."` Under ADR 0004 there is no bot; the drill demonstrates that the required status check blocks the merge button, regardless of who clicks it.
- `docs/ways_of_working.md` §3.3: same substitution, `"show that the bot can't merge the drill PR"` → `"show that the drill PR can't be merged."`

### 3.3 Scope move

Four verifier bullets in M2 B11 targeted files that don't exist in the repo yet:

| Verifier | Target | Milestone it moved to |
|---|---|---|
| `full_refresh: false` scanner | dbt `schema.yml` | M4 |
| `dbt build --empty` CI job | dbt project | M4 |
| Retention / soft-delete / cleanup-policy scanner | `terraform/**` | M5 |
| Dev-dataset-expiration scanner | `terraform/**` | M5 |

The M2 B11 parenthetical was rewritten: "Left in M2: the required-check drills, newly unblocked by Part 1 (2026-11-20). Deferred to the milestones where the target files land: …"

M4 and M5 each got one new bullet describing the deferred verifiers they inherited, framed as "deferred from M2 — target now exists."

### 3.4 Branch, review, merge

- Branch `docs/m2-b11-cascade-tail` from `build/agentic`. Two modified files, one commit `edf20a7`.
- Pre-commit: large-file, merge-conflict, end-of-file, trailing-whitespace, detect-private-key, gitleaks all passed; python/yaml/toml/sql checks skipped (no matching files).
- PR #50 opened with a commit-message body, no AI co-author trailer.
- Squash-merged by the author into `build/agentic`. Local sync via `git switch build/agentic && git pull && git branch -d docs/m2-b11-cascade-tail`.

## 4. Author Setup Part 2 Execution

Executed interactively, one Console/Cloud-Shell step at a time. The agent proposed every command; the author ran each one in his own browser or Cloud Shell under his own identity (ADR 0004 §2).

### 4.1 §2.1 — Project, billing, budget, quota (Console)

**Project ID:** `oss-pulse-dev-2026` (locked at creation). Year `2026` chosen over `2027` because the project was created on 2026-12-01.

**Steps completed:**

1. Project created with billing linked to the author's billing account.
2. Pub/Sub API enabled; topic `osp-budget-dev` created.
3. $2/month budget scoped to `oss-pulse-dev-2026` only, with email alerts at 50% and 100% and the `osp-budget-dev` topic as a notification channel.
4. BigQuery query quota set at 10.24 GiB/day.
5. `iam.serviceAccountKeyExpiryHours` org policy tested: not available on this account.

**Findings surfaced in this section:**

- **New budget Enforcement toggle.** Google added an "Enforcement" selector to the budget creation flow sometime in 2026: "Alerts only" vs "Spend cap enforcement (available for limited services)." Picked "Alerts only" — the hard cap is the billing kill switch (§2.3 below), which covers every service; the built-in spend cap only covers a limited subset (not BigQuery, GCS or Cloud Run) and would introduce dual-cap behavior without closing a real gap. Noted inline in `docs/author_setup.md` §2.1 step 3 in PR #53.
- **Quota editor TiB-only granule.** The "Edit quota" panel for `Query usage per day` offered only TiB in its unit dropdown. Default was 200 TiB. Entering `10240` in TiB would have been 1,000× over target. Workaround: typed `0.01` with the TiB unit. Google accepted the decimal, auto-approved (`Adjustable: Yes`), and the effective cap landed at 10,486 MiB (10.24 GiB) — close enough to the design's 10 GiB. Noted inline in `docs/author_setup.md` §2.1 step 4 in PR #53.
- **Org Policy unavailable on personal account.** `gcloud org-policies describe iam.serviceAccountKeyExpiryHours --effective --project=oss-pulse-dev-2026` returned "API not enabled," with gcloud prompting to enable and retry. Answered `n`: enabling it would do nothing because org policies require an attached organization, which personal Google accounts don't have. Finding recorded in `docs/security.md` §3.1 under the dashboard-key rotation discussion (PR #53): the dashboard key's 90-day manual rotation is the only expiry guard for dev; flagged for re-measurement at prod cutover.

**Project number (captured from §2.2's API-enable operation):** `840651910094`.

### 4.2 §2.2 — Build identity + bucket (Cloud Shell)

All commands matched `docs/author_setup.md` §2.2 as written.

- Enabled `bigquery.googleapis.com`, `storage.googleapis.com`, `iamcredentials.googleapis.com`.
- Created `osp-builder-dev@oss-pulse-dev-2026.iam.gserviceaccount.com`.
- Granted `roles/bigquery.dataEditor` and `roles/bigquery.jobUser` at the project level.
- Created bucket `gs://osp-raw-events-dev` in `us-central1` with uniform bucket-level access; applied a 7-day object-deletion lifecycle rule; granted `osp-builder-dev` `roles/storage.objectUser` on the bucket.

Bucket name `osp-raw-events-dev` was available globally — no suffix needed; no cascade into `DECISIONS.md` §4 or the access matrix required.

### 4.3 §2.3 — Kill switch deploy + drill

**Setup:**

- Cloned the repo into Cloud Shell: `git clone https://github.com/robertharmon/oss-pulse && cd oss-pulse && git switch build/agentic && cd killswitch`.
- Ran `./deploy.sh deploy oss-pulse-dev-2026 dev simulate`.

**First-deploy failure.** The script enabled the required APIs, created `osp-killswitch-dev`, applied the three IAM grants (`billing.projectManager` on the project, `browser` on the project, `billing.viewer` on the billing account), and then failed at function deployment with:

```
ERROR: (gcloud.functions.deploy) ResponseError: status=[403], ...
Caller does not have required permission to use project oss-pulse-dev-2026.
Grant the caller the roles/serviceusage.serviceUsageConsumer role ...
```

The trigger service account (the `osp-killswitch-dev` SA, passed as `--trigger-service-account`) was missing `roles/serviceusage.serviceUsageConsumer`, which 2nd-generation Cloud Functions Eventarc triggers require for the trigger-validation step. The script's three grants didn't include it.

**Workaround applied by hand:**

```bash
gcloud projects add-iam-policy-binding oss-pulse-dev-2026 \
  --member="serviceAccount:osp-killswitch-dev@oss-pulse-dev-2026.iam.gserviceaccount.com" \
  --role=roles/serviceusage.serviceUsageConsumer \
  --condition=None
```

Waited ~60 s for IAM propagation. Re-ran `./deploy.sh deploy ... simulate`. Idempotent re-runs of the earlier steps (API-enable, SA create, grants) were no-ops; the function deployment proceeded to completion.

**Simulate drill.** `./deploy.sh drill oss-pulse-dev-2026 dev` published the fake over-budget message. Log inspection ~60 s later showed:

```
LEVEL: WARNING
LOG: kill switch: simulated
```

at 2026-12-01 18:51:38 UTC. Simulate "done when" satisfied.

**Live deploy and drill.** Re-ran `./deploy.sh deploy ... live`, then `./deploy.sh drill ... dev`. Log at 2026-12-01 18:55:14 UTC showed:

```
LEVEL: WARNING
LOG: kill switch: disabled
```

Billing was unlinked from `oss-pulse-dev-2026`. Verified in the Console. Re-linked billing via the Console (Billing → Account management → Link a billing account). Services resumed within a minute. C9 "done when" satisfied (live drill unlinks billing, re-linking restores).

**Finding:** the missing `serviceusage.serviceUsageConsumer` grant in `deploy.sh` is a reproducibility bug. Open-looped in `OPEN_LOOPS.md` for a code fix in a future session (PR #53); the walkthrough in `docs/author_setup.md` §2.3 now documents the workaround inline.

### 4.4 §2.5 — CI Workload Identity Federation (Cloud Shell + GitHub UI)

**Verified repo numeric ID matches the hardcoded value in the walkthrough.** `curl https://api.github.com/repos/robertharmon/oss-pulse` returned `"id": 1406578436`, matching the walkthrough's hardcoded attribute condition.

**Cloud Shell block A** (APIs + SA + BigQuery roles). Enabled `iam.googleapis.com` and `sts.googleapis.com`. Created `osp-ci-dev@oss-pulse-dev-2026.iam.gserviceaccount.com`, granted `roles/bigquery.dataEditor` and `roles/bigquery.jobUser`.

**Cloud Shell block B** (WIF pool + provider + trust binding). Created pool `github`, OIDC provider `github-oidc` with:

- `attribute-mapping=google.subject=assertion.sub,attribute.repository_id=assertion.repository_id`
- `attribute-condition="assertion.repository_id == '1406578436' && assertion.event_name != 'pull_request_target'"`

Bound `osp-ci-dev` as `roles/iam.workloadIdentityUser` for the principal set scoped to `repository_id/1406578436`.

**GitHub UI block C** (two repository variables, not secrets):

- `GCP_DEV_WIF_PROVIDER` = `projects/840651910094/locations/global/workloadIdentityPools/github/providers/github-oidc`
- `GCP_DEV_CI_SA` = `osp-ci-dev@oss-pulse-dev-2026.iam.gserviceaccount.com`

**Block D** (drill). Wrote a throwaway workflow at `.github/workflows/wif-drill.yml` on branch `chore/wif-drill`:

- Triggers: `pull_request`, `workflow_dispatch`.
- Top-level `permissions: contents: read; id-token: write`.
- Steps: `actions/checkout` (pinned SHA from existing CI), `google-github-actions/auth@7c6bc770dae815cd3e89ee6cdf493a5fab2cc093` (v3, SHA verified via `gh api repos/google-github-actions/auth/git/refs/tags/v3 --jq .object.sha`), then `bq query --use_legacy_sql=false --nouse_cache 'SELECT 1 AS n'`.

PR #51 opened against `build/agentic`. `wif-drill / dev-bq-select-1` went green in ~20 s. "Done when" satisfied: a workflow on a test branch authenticated via `google-github-actions/auth` and ran `select 1` against dev BigQuery. PR #51 closed without merging; branch `chore/wif-drill` deleted.

## 5. ADR 0005 — Personal Google Account (PR #52)

### 5.1 The blocker

Mid-way through §2.1 the author attempted to create a dedicated oss-pulse Google account (per the original DECISIONS §1). Google's new-account signup refused his phone number with its per-number usage limit — an anti-abuse mechanism whose reset timing is undocumented and reportedly ranges from weeks to months. No alternate verification path (Google Voice, second phone) was available.

### 5.2 Options considered

- **Use the existing personal Google account.** Breaks the "dedicated account" rule. Preserves every project-level safety mechanism (kill switch, quotas, dataset expiration, ADR 0004's no-`gcloud`-on-agent posture).
- **Wait for the phone-number limit to reset.** Zero cost. Opaque timeline, blocks all pipeline work indefinitely.
- **Google Workspace with custom domain.** ~$6/month Workspace + ~$12/year domain. Breaks the $0/month target that is a foundational constraint (DECISIONS §1, ADR 0001).
- **Family member's phone.** Creates account-recovery entanglement with someone whose Google account the author doesn't control — strictly worse than account-sharing.

### 5.3 Decision

Use the existing personal Google account. Recorded as ADR 0005. DECISIONS §1 amended with a pointer at the top (not a rewrite of the main body) and a change-log entry. Every downstream document that referenced "the author's dedicated Google account" continues to make sense if read as "the author's Google account for this project" — no cascade rewrite required beyond DECISIONS §1.

### 5.4 Trade-offs recorded

- **Lost:** account-level billing/IAM/audit separation; account-level credential blast radius.
- **Preserved:** project-level isolation; kill switch; quotas; dataset/bucket expiration; ADR 0004 posture.
- **Mitigation for the lost separation:** password manager + hardware 2SV on the primary account (already in place).

### 5.5 Branch, review, merge

- Branch `docs/adr-0005-personal-account` from `build/agentic`.
- Two files: new `docs/adr/0005-personal-google-account.md` and modified `DECISIONS.md`.
- First commit mis-used PR #53's commit message (pasted the wrong block). Fixed with `git commit --amend -m "..."` carrying the right ADR-0005 title and body. Pre-commit re-ran cleanly on the amend.
- Pushed as `35131ef`; PR #52 opened against `build/agentic`; squash-merged by the author.

## 6. Session 09 Findings Cascade (PR #53)

### 6.1 Scope

Three Console-UI changes and one `deploy.sh` reproducibility bug, folded into the operating docs so the next reader doesn't trip the same wires.

### 6.2 Changes

| File | Change |
|---|---|
| `OPEN_LOOPS.md` | New entry: `killswitch/deploy.sh` is missing the `serviceusage.serviceUsageConsumer` grant on the trigger service account. Walkthrough has the workaround; code fix deferred. |
| `docs/author_setup.md` §2.1 step 3 | Note added: new Console "Enforcement" toggle on budgets — pick "Alerts only." Billing kill switch is the hard cap. |
| `docs/author_setup.md` §2.1 step 4 | Note added: quota editor now defaults to TiB-only granule; type `0.01` with the TiB unit for 10.24 GiB/day. |
| `docs/author_setup.md` §2.1 step 5 | Note added: `iam.serviceAccountKeyExpiryHours` not available on personal (no-organization) accounts; answer `n` to gcloud's enable-and-retry prompt. |
| `docs/author_setup.md` §2.3 | Workaround added inline for the missing `serviceusage.serviceUsageConsumer` grant, pointing at the open-loop entry for the code fix. |
| `docs/author_setup.md` change log | 2026-12-01 row summarising the four notes. |
| `docs/security.md` §3.1 | Bullet added under the dashboard-key rotation discussion recording the Session 09 measurement: org policy unavailable on dev (personal account), 90-day manual rotation is the only expiry guard; flag for re-measurement at prod cutover. |
| `docs/security.md` change log | 2026-12-01 row. |

### 6.3 Branch, review, merge

- Branch `docs/session-09-findings` from `build/agentic` (cut after PR #52 merged).
- Three files, one commit `97748f6`.
- Pre-commit passed; PR #53 opened against `build/agentic`; squash-merged by the author.

## 7. Deferred Items

### Deferred to Session 10

- **Session 09 doc PR** — this file plus a `DECISION_LOG.md` update covering S09. Not landed in the three Session 09 PRs because the session was still in progress at those merge points.
- **M2 B11 required-check drills** — newly unblocked by Part 1 (2026-11-20) and now by Part 2 (2026-12-01). For each existing verifier CI job (`red-proof`, `commit-paths`, `failure-mode-coverage`, `doc-commands`, `workflow-policy`, plus the seven B6 jobs), a drill PR plants a bad input, the check goes red, and the check is added as a required status check in the `protect-build-agentic` ruleset. The author needs to wire each required check in the GitHub UI as it lands. Likely a focused session.
- **`.claude/settings.json` deny rules** (ADR 0002 §2) — block `gcloud billing`, `gcloud iam`, `gcloud projects`, and commands naming the prod project ID. The agent drafts the JSON; the author pastes (agents never edit that file).
- **`killswitch/deploy.sh` code fix** — add the `serviceusage.serviceUsageConsumer` grant so a cutover-day deploy doesn't repeat today's by-hand step. `OPEN_LOOPS.md` tracks it.
- **Google spend-cap toggle historical note** — not needed as a doc update; already captured inline in `author_setup.md` §2.1 step 3.
- **First M3 ingest work** — now unblocked. `s1_gharchive_hour_to_gcs_parquet` and `s2_gharchive_gcs_parquet_to_bq_raw`, test-first, with `raw_ingest_audit` and Great Expectations in-ingest.

### Still open from earlier sessions

- **`OPEN_LOOPS.md` CI status checks → `protect-main`** — open since B6 landed; waits on the author.
- **`OPEN_LOOPS.md` add GitHub repo topics** — housekeeping, author action.
- **`OPEN_LOOPS.md` `git config --global fetch.prune true`** — housekeeping, author action.

### Not scheduled

- **Quiz 09** — no ELI5 topics came up in this session; no quiz file to create. The declined Quiz 07 remains as the only untended quiz artifact.

## 8. Files Changed

### Merged in PR #50 (squash commit on `build/agentic`)

| File | Status | Change |
|---|---|---|
| `docs/roadmap.md` | modified | M2 B11 drill-wording fix; four verifier bullets moved to M4 and M5; two 2026-12-01 change-log rows |
| `docs/ways_of_working.md` | modified | §3.3 drill-wording fix; 2026-12-01 change-log row |

### Merged in PR #52 (squash commit on `build/agentic`)

| File | Status | Change |
|---|---|---|
| `docs/adr/0005-personal-google-account.md` | new | The ADR itself — context, decision, alternatives, consequences, review date |
| `DECISIONS.md` | modified | §1 blockquote pointer to ADR 0005; 2026-12-01 change-log row |

### Merged in PR #53 (squash commit on `build/agentic`)

| File | Status | Change |
|---|---|---|
| `OPEN_LOOPS.md` | modified | New entry: `deploy.sh` missing `serviceusage.serviceUsageConsumer` grant |
| `docs/author_setup.md` | modified | §2.1 steps 3, 4, 5 inline notes; §2.3 workaround note; change-log row |
| `docs/security.md` | modified | §3.1 dashboard-key bullet addendum; change-log row |

### Created and discarded (not in repo)

| File | Status | Change |
|---|---|---|
| `.github/workflows/wif-drill.yml` | temporary | Written on branch `chore/wif-drill` for WIF verification (PR #51); PR closed without merging; branch deleted both locally and on origin |

### Not in any session PR (will be in the Session 09 session-doc PR)

| File | Status | Change |
|---|---|---|
| `documentation/Session09_20261201_part_2_dev_project_adr0005.md` | new | This file |
| `documentation/DECISION_LOG.md` | modified | S09 row and Current Outlook update |

### Memory

No memory writes this session.

## 9. External State Changed (Not in Repo)

### GCP — project `oss-pulse-dev-2026`

| Where | Change |
|---|---|
| Project | `oss-pulse-dev-2026` created, linked to the author's billing account |
| Pub/Sub | Topic `osp-budget-dev` created |
| Billing | $2/month budget scoped to the project, 50% + 100% email alerts, notification channel wired to `osp-budget-dev`, Enforcement set to "Alerts only" |
| BigQuery | Query usage per day quota set to 10.24 GiB (`0.01` TiB) |
| APIs enabled | `bigquery`, `storage`, `iamcredentials`, `cloudfunctions`, `run`, `cloudbuild`, `artifactregistry`, `eventarc`, `pubsub`, `cloudbilling`, `iam`, `sts` |
| Service account | `osp-builder-dev` with `bigquery.dataEditor` + `bigquery.jobUser` at project level |
| Service account | `osp-killswitch-dev` with `billing.projectManager` + `browser` at project level, `billing.viewer` at billing-account level, and `serviceusage.serviceUsageConsumer` at project level (applied by hand; needs to go into `deploy.sh`) |
| Service account | `osp-ci-dev` with `bigquery.dataEditor` + `bigquery.jobUser` at project level |
| GCS bucket | `gs://osp-raw-events-dev` in `us-central1`, uniform bucket-level access, 7-day lifecycle rule on object age; `osp-builder-dev` granted `storage.objectUser` |
| Cloud Function | `osp-killswitch-dev` deployed in **live** mode, triggered by Pub/Sub topic `osp-budget-dev`; successfully fired in both simulate and live drills |
| Workload Identity | Pool `github`, OIDC provider `github-oidc`, trust scoped by `repository_id == '1406578436'` and `event_name != 'pull_request_target'`; `osp-ci-dev` bound as `workloadIdentityUser` for that principal set |

### GitHub — repo `robertharmon/oss-pulse`

| Where | Change |
|---|---|
| Repository variables (not secrets) | `GCP_DEV_WIF_PROVIDER` = `projects/840651910094/locations/global/workloadIdentityPools/github/providers/github-oidc`; `GCP_DEV_CI_SA` = `osp-ci-dev@oss-pulse-dev-2026.iam.gserviceaccount.com` |
| PRs | #50, #52, #53 merged into `build/agentic`; #51 closed without merging |
| Branches | `chore/wif-drill`, `docs/m2-b11-cascade-tail`, `docs/adr-0005-personal-account`, `docs/session-09-findings` deleted both locally and on origin after their merges or closures |

### Not changed, worth noting

- `main` remains frozen at `baseline-pre-agentic`.
- `protect-main` and `protect-build-agentic` rulesets unchanged — no new required status checks wired in this session.
- `.claude/settings.json` unchanged — the ADR 0002 §2 deny rules remain unapplied; deferred to Session 10.
