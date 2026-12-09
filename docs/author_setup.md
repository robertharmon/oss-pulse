# Author setup checklist

> Accounts, grants and settings that only the author creates. Agents never
> create accounts, touch billing, apply IAM, or change repo settings
> ([ADR 0002](adr/0002-agentic-build-out-and-isolated-dev.md), as amended
> by [ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md): **no
> bot identities, no `gcloud` login on the agent machine**). Work top to
> bottom; each part has a "done when" check.
>
> **All commands below run as the author**, either in the GitHub UI, in
> Cloud Shell under the author's Google login, or in the author's own
> local terminal. The agent machine never holds a GCP credential. The
> agent proposes commands; the author runs them and pastes the result
> back if the agent needs to see it.
>
> Section numbering is preserved across the ADR-0004 rewrite: deleted
> sub-sections are kept as short "removed" markers so other docs' links
> stay valid.
>
> Placeholders: `<yyyy>` is the year in the project ID.

---

## Part 1 — GitHub (do now)

### 1.1 Branch rules (GitHub UI) — **done 2026-11-20**
1. **Settings → Rules → `protect-main` → edit:**
   - Turn on **Require a pull request before merging → Required
     approvals: 1**, and **Require review from Code Owners**.
   - Under **Bypass list**, add the **Repository admin** role, set to "For
     pull requests only". You can still merge your own PRs through a
     ruleset-compliant path; nothing else can.
2. **Settings → Rules → New branch ruleset `protect-build-agentic`**,
   targeting branch `build/agentic` by **Include by pattern** (literal
   string `build/agentic`, no `refs/heads/` prefix, no wildcards):
   - Require a pull request before merging, **0 approvals** (the gate is
     required status checks, not human review — the single final
     `build/agentic → main` PR is the review that matters).
   - Block force pushes. Restrict deletions.
   - **Bypass list: empty.** Nothing pushes directly to `build/agentic`.
   - **Do not** tick "Require review from Code Owners" on this ruleset.
   - Required status checks get added with backlog B11. The agent will
     tell you exactly which.

Verification (run in a terminal, or ask the agent to propose it):

```bash
gh api repos/robertharmon/oss-pulse/rulesets --jq '.[] | {name, target, enforcement}'
```

Both rulesets should appear with `"enforcement": "active"`.

### 1.2 Bot Google account — **removed**
[ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md) eliminated
the bot Google account. No step here.

### 1.3 Bot GitHub account — **removed**
[ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md) eliminated
the bot GitHub account. The author's own GitHub login on the agent
machine is the only one. No agent-machine credential swap, no classic
PAT, no forwarded Gmail.

### 1.4 Repo security settings (GitHub UI)
**Settings → Advanced Security** (`docs/security.md` §6–§7):
1. Turn on **Private vulnerability reporting**. `SECURITY.md` points
   reporters to it.
2. Turn on **Dependabot alerts**.
3. Turn on **Secret scanning** and **Push protection**.
4. **Settings → Actions → General:** turn on **Require actions to be
   pinned to a full-length commit SHA**.
5. **Settings → Environments → New environment `ci-alerts`:** deployment
   branches `main` and `build/agentic` only. Add the Discord webhook URL
   (from the Discord channel's Edit Channel → Integrations → Webhooks
   page) as its secret `DISCORD_WEBHOOK_URL` when the channel exists
   (backlog C7; [ADR 0007](adr/0007-discord-alerts.md)). Never as a
   repository secret.

**Done when:** the repo's **Security** tab shows "Report a vulnerability",
and a workflow using an unpinned action fails to start.

---

## Part 2 — Dev project (before milestone 2's BigQuery work)

> **Status (2026-12-09):** executed 2026-12-01 in Session 09. The
> procedures below are kept as historical reference for how the dev
> project came up. **Going forward, dev resources are managed by
> Terraform via `terraform import`** per
> [ADR 0008](adr/0008-terraform-for-dev-and-prod-via-import.md) —
> future dev changes go through PRs, not Cloud Shell. The import
> itself is deferred until the HashiCorp CI breach advisory
> (HCSEC-2026-64) clears.

### 2.1 Project, billing and quota (Console)
1. Create project `oss-pulse-dev-<yyyy>`. Link your billing account.
2. **Pub/Sub topic first:** enable the Pub/Sub API and create topic
   `osp-budget-dev`.
3. **Billing → Budgets & alerts → new budget**, scoped to this project:
   - Amount: $2/month.
   - Email alerts at 50% ($1) and 100% ($2).
   - Under "Manage notifications", connect topic `osp-budget-dev`.
   - **If the UI shows an "Enforcement" toggle with "Alerts only" vs
     "Spend cap enforcement" (added to the Console sometime in 2026):**
     pick **Alerts only**. The hard cap is the billing kill switch
     (§2.3), which covers every service; the built-in spend cap only
     covers a limited subset (not BigQuery, GCS or Cloud Run) and would
     introduce dual-cap behavior without closing a real gap.
4. **IAM & Admin → Quotas**, filter "BigQuery API" → **Query usage per
   day** → 10 GB (10,240 MiB).
   - **If the quota editor's unit dropdown only offers TiB** (Google
     tightened the granule around 2026-12), type `0.01` into the value
     field with the TiB unit. That gives 10.24 GiB/day — Google accepts
     the decimal and auto-approves it. A per-user quota at 10 GiB using
     "Query usage per user per day" is the fallback if decimals are
     refused.
5. **Test whether this project accepts the service-account key-expiry
   policy** (`docs/security.md` §3.1). In Cloud Shell:
   ```
   gcloud org-policies describe iam.serviceAccountKeyExpiryHours \
     --effective --project=oss-pulse-dev-<yyyy>
   ```
   Then try setting it to `2160h` (IAM & Admin → Organization Policies →
   "Service account key expiry duration in hours"). Tell the agent
   whether it was accepted; it records the answer in the security doc.
   - **Measured 2026-12-01 on a personal (no-organization) Google
     account:** the Org Policy API is not enabled by default and
     enabling it would do nothing, because org policies require an
     attached organization that personal accounts don't have. Answer
     `n` to gcloud's "enable and retry?" prompt. Finding recorded in
     `docs/security.md` §3.1.

### 2.2 Build identity, bucket (Cloud Shell)
`osp-builder-dev` is **not impersonated by any user**
([ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md)). It's
attached to the dev Cloud Run jobs on their first test runs; the author
runs builder-side `gcloud`/`bq` commands under his own Owner login.

```
PROJECT=oss-pulse-dev-<yyyy>
gcloud services enable bigquery.googleapis.com storage.googleapis.com \
  iamcredentials.googleapis.com --project=$PROJECT

gcloud iam service-accounts create osp-builder-dev --project=$PROJECT \
  --display-name="oss-pulse build agent (dev only)"
SA=osp-builder-dev@$PROJECT.iam.gserviceaccount.com

# What osp-builder-dev can do (dev only): build datasets/tables and run queries.
gcloud projects add-iam-policy-binding $PROJECT \
  --member=serviceAccount:$SA --role=roles/bigquery.dataEditor
gcloud projects add-iam-policy-binding $PROJECT \
  --member=serviceAccount:$SA --role=roles/bigquery.jobUser

# The dev bucket, with 7-day auto-delete, and osp-builder-dev's access to it.
gcloud storage buckets create gs://osp-raw-events-dev --project=$PROJECT \
  --location=us-central1 --uniform-bucket-level-access
cat > /tmp/lifecycle.json <<'JSON'
{"rule": [{"action": {"type": "Delete"}, "condition": {"age": 7}}]}
JSON
gcloud storage buckets update gs://osp-raw-events-dev --lifecycle-file=/tmp/lifecycle.json
gcloud storage buckets add-iam-policy-binding gs://osp-raw-events-dev \
  --member=serviceAccount:$SA --role=roles/storage.objectUser
```
- **Bucket names are global.** If `osp-raw-events-dev` is taken, pick a
  suffixed name and tell the agent; it updates DECISIONS §4 and the access
  matrix.
- **The bot-account token-creator grant has been removed** under ADR 0004.
  No user needs to impersonate `osp-builder-dev`; only the dev Cloud Run
  jobs act as it.
- **If the dev Cloud Run jobs later hit a "quota project" or `serviceusage`
  permission error,** also grant the service account
  `roles/serviceusage.serviceUsageConsumer`. The agent will say so in
  `QUESTIONS.md`.

### 2.3 Kill switch (backlog C9)
The function is in `killswitch/`; deploy it from Cloud Shell with
`killswitch/deploy.sh`, because it needs billing permissions the agent must
never hold. The script enables the APIs, creates `osp-killswitch-dev`,
applies exactly the access matrix's four grants, and deploys the function
on the `osp-budget-dev` topic.

1. **Deploy in simulate mode** (logs only), then **drill**:
   ```bash syntax-only
   git clone https://github.com/robertharmon/oss-pulse && cd oss-pulse
   git switch build/agentic && cd killswitch
   ./deploy.sh deploy oss-pulse-dev-<yyyy> dev simulate
   ./deploy.sh drill  oss-pulse-dev-<yyyy> dev
   ```
   **Done when** the function's log shows `kill switch: simulated` with
   `cost_amount: 99.0`.
   - **Known gap (Session 09, 2026-12-01):** `deploy.sh` doesn't grant
     the trigger service account `roles/serviceusage.serviceUsageConsumer`,
     which 2nd-gen Cloud Functions Eventarc triggers now require. First
     `deploy ... simulate` fails with a `403 ... serviceusage.services.use`
     error. Workaround until `deploy.sh` is updated (tracked in
     `OPEN_LOOPS.md`):
     ```bash
     gcloud projects add-iam-policy-binding oss-pulse-dev-<yyyy> \
       --member="serviceAccount:osp-killswitch-dev@oss-pulse-dev-<yyyy>.iam.gserviceaccount.com" \
       --role=roles/serviceusage.serviceUsageConsumer \
       --condition=None
     # wait ~60s for IAM propagation, then re-run ./deploy.sh deploy ...
     ```
2. **Switch it live** (same command, `live` instead of `simulate`).
   Optionally drill again to watch billing unlink, then re-link billing in
   the Console (Billing → Account management). The function itself stops
   too when billing unlinks; that's Google's design and expected.

**Done when** (backlog C9): the live drill unlinks billing on the dev
project, and re-linking restores it.

### 2.4 Agent machine `gcloud` login — **removed**
[ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md) eliminated
the agent machine's GCP credential. The agent machine has no `gcloud`
install login. All GCP actions go through the author in Cloud Shell.

### 2.5 CI's dev identity (Cloud Shell)
GitHub Actions needs its own way into dev BigQuery for the dbt and dry-run
checks (access matrix §2, §4.1). It uses Workload Identity Federation, so
there's no key. (Unchanged by ADR 0004 — WIF never used a bot account.)
```
PROJECT=oss-pulse-dev-<yyyy>
PROJECT_NUMBER=$(gcloud projects describe $PROJECT --format='value(projectNumber)')
gcloud services enable iam.googleapis.com sts.googleapis.com --project=$PROJECT

gcloud iam service-accounts create osp-ci-dev --project=$PROJECT \
  --display-name="oss-pulse CI (dev only)"
CI_SA=osp-ci-dev@$PROJECT.iam.gserviceaccount.com
gcloud projects add-iam-policy-binding $PROJECT \
  --member=serviceAccount:$CI_SA --role=roles/bigquery.dataEditor
gcloud projects add-iam-policy-binding $PROJECT \
  --member=serviceAccount:$CI_SA --role=roles/bigquery.jobUser

# Trust GitHub's tokens, but only from this repository (by numeric ID),
# and never from pull_request_target.
gcloud iam workload-identity-pools create github --project=$PROJECT \
  --location=global --display-name="GitHub Actions"
gcloud iam workload-identity-pools providers create-oidc github-oidc \
  --project=$PROJECT --location=global --workload-identity-pool=github \
  --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id" \
  --attribute-condition="assertion.repository_id == '1406578436' && assertion.event_name != 'pull_request_target'"

gcloud iam service-accounts add-iam-policy-binding $CI_SA --project=$PROJECT \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.repository_id/1406578436"
```
- Dev maps only `repository_id`. The `gh_env` mapping is for prod's
  Environment-gated identities (Part 3).
- Then add two **repository variables** (not secrets) in GitHub:
  `GCP_DEV_WIF_PROVIDER` =
  `projects/<number>/locations/global/workloadIdentityPools/github/providers/github-oidc`,
  and `GCP_DEV_CI_SA` = the `osp-ci-dev` email.

**Done when:** a workflow on a test branch authenticates with
`google-github-actions/auth` and runs `select 1` in dev.

---

## Part 3 — Prod project (at cutover)

Prod setup follows `docs/cutover_runbook.md`, written by the agent near the
end of the build. It mirrors Part 2 (budget $5, quota, kill switch), plus
the GitHub Environments (`prod-plan`, `prod-apply`, `prod-deploy`) with
you as required reviewer. You run it from your own login, in a session
where the agent reads the output but holds no prod credentials.

---

## Change log

| Date | Change |
|---|---|
| 2026-11-11 | Initial version, per ADR 0002. |
| 2026-11-11 | Review fixes: branch rules moved to Part 1 (`main` requires approval, `build/agentic` protected now); classic token instead of fine-grained; clear Windows Credential Manager; agent SA gets `dataEditor` + `jobUser`; dev bucket with 7-day lifecycle; Pub/Sub topic created before the budget; `gcloud` impersonation configured. |
| 2026-11-18 | §1.3 step 5: commit authorship (Q1 answered). §1.4 added: private vulnerability reporting, Dependabot alerts, secret scanning. |
| 2026-11-20 | [ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md): §§1.2, 1.3 and 2.4 replaced by one-line "removed" markers (bot Google account, bot GitHub account, agent-machine `gcloud` login). §2.2 drops the `iam.serviceAccountTokenCreator` grant to `<bot-email>`. Front matter rewritten to say every command runs as the author. §1.1 marked done. Section numbers preserved so other docs' links don't break. |
| 2026-12-01 | §2.1 notes added: new Console "Enforcement" toggle on budgets (pick "Alerts only"); quota UI now TiB-only by default (type `0.01` for 10.24 GiB); Org Policy unavailable on personal accounts. §2.3 notes the missing `serviceusage.serviceUsageConsumer` grant in `deploy.sh` with the by-hand workaround (tracked in `OPEN_LOOPS.md`). |
| 2026-12-07 | Applied [ADR 0007](adr/0007-discord-alerts.md): §1.3 step 5 Slack webhook step → Discord webhook step (create via Discord channel's Edit Channel → Integrations → Webhooks); secret name `SLACK_WEBHOOK_URL` → `DISCORD_WEBHOOK_URL`. |
