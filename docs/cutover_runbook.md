# Cutover runbook

> How the author takes oss-pulse from `build/agentic` code-complete to live
> prod. Step-by-step. Run the stages in order. If any `Verify` step fails,
> stop and follow the **Rollback** block at the end of its stage; do not
> continue to the next stage with a broken predecessor.
>
> **Who runs this.** The author, under his own Owner login, in Cloud Shell
> (`gcloud`, `bq`, `gh`) and locally (`terraform`, `git`, `uv`). The agent
> reads output; the agent never runs any command in this file.
> ([ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md) §3.)
>
> **When this runs.** After M7's other items are done (deploy workflow,
> alerting, final red-team, docs polish) and before `build/agentic` merges
> into `main`. Per `docs/roadmap.md` §1.2, the merge comes *inside* this
> runbook (stage 2), not before it.
>
> **Commands in `bash syntax-only` blocks** are parsed by the executable-docs
> verifier (`scripts/run_doc_commands.py`) but not run in CI — they need
> prod credentials CI doesn't have.

---

## 0. Preconditions

Confirm all of the following before starting. If any is false, fix it
first; the cutover is not the moment to improvise.

- [ ] `build/agentic` CI is green; the branch is code-complete per M7's
  "Deploy workflow", "Alerting", "Docs polish", "Final red-team" items.
- [ ] `docs/author_setup.md` Part 2 is complete (dev project live, kill
  switch drilled, CI's WIF identity working).
- [ ] You have the dev project's project ID and project number.
- [ ] You have ~2 hours blocked off. The runbook is sequential; no clock
  pressure means better decisions at each `Verify` step.
- [ ] Billing account ID known, and the billing kill-switch for dev has
  been drilled and reset (so you've seen the unlink/relink flow once).
- [ ] You have a browser signed into the GitHub account that owns the
  repo (for Environments setup in stage 1).
- [ ] You have a Discord server where you can create a webhook URL and
  test it ([ADR 0007](adr/0007-discord-alerts.md) §3).

**Values you will substitute throughout.** Set them in your shell once so
you can paste commands verbatim:

```bash syntax-only
export PROD_PROJECT=oss-pulse-prod-2026
export DEV_PROJECT=oss-pulse-dev-2026
export REGION=us-central1
export BILLING_ACCOUNT_ID=XXXXXX-XXXXXX-XXXXXX
export REPO=robertharmon/oss-pulse
```

---

## 1. GitHub Environments (before anything else)

**Why first.** The `prod-plan`, `prod-apply`, and `prod-deploy` workflows
reference these Environments. The first workflow run that names an
Environment *creates* it if it doesn't exist — unprotected. We must create
them with protection rules first (`docs/access_matrix.md` §2).

1. In the GitHub repo UI: **Settings → Environments → New environment**.
2. Create three: `prod-plan`, `prod-apply`, `prod-deploy`.
3. On each: **Required reviewers → add yourself**. Save.
4. On `prod-apply` and `prod-deploy`: **Deployment branches → Selected
   branches → add `main`**. Save. (`prod-plan` can accept any branch so
   plans run on PRs.)

**Verify.**

- [ ] All three Environments appear in Settings → Environments.
- [ ] Each shows the "required reviewer" lock and (for apply/deploy) the
  `main`-only branch restriction.

**Rollback.** Delete the Environment and recreate. Nothing in prod depends
on them yet.

---

## 2. Merge `build/agentic` → `main`

Per `docs/roadmap.md` §1.2: merge happens inside the cutover so prod's
Environment-gated workflows have `main` to deploy from.

```bash syntax-only
# Fetch the latest state of both branches.
git fetch origin build/agentic main

# Verify build/agentic is ahead of main by exactly the agentic work.
git log --oneline origin/main..origin/build/agentic | head -20
```

1. Open a PR from `build/agentic` into `main` through the GitHub UI
   (`gh pr create --base main --head build/agentic`).
2. Wait for CI to go green.
3. **Rebase and merge** (not squash — preserves the per-PR history
   documented in session docs; ADR 0002 §4).
4. Tag the result:
   ```bash syntax-only
   git fetch origin main
   git tag -a v1-cutover-start origin/main -m "Cutover start"
   git push origin v1-cutover-start
   ```

**Verify.**

- [ ] `origin/main` now carries every PR from the build.
- [ ] `v1-cutover-start` tag exists on the remote.

**Rollback.** `git revert` the merge as a new PR into `main` — never force
push. `protect-main` would reject it anyway. Prod resources don't exist
yet; `main` being wrong is costless to correct.

---

## 3. Prod project, billing, quota

Mirrors `docs/author_setup.md` Part 2's §2.1.

1. **Console → New project** named `oss-pulse-prod-2026` (or the suffix
   you've been using). Link it to your billing account.
2. **Pub/Sub API → create topic `osp-budget-prod`.**
3. **Billing → Budgets & alerts → new budget:**
   - Amount: $5/month.
   - Email alerts at 50% / 100%.
   - Notification topic: `osp-budget-prod`.
   - Enforcement: **Alerts only** (the kill switch is the hard cap).
4. **IAM & Admin → Quotas → BigQuery API → Query usage per day:** 10 GB
   (or 0.01 TiB if the unit dropdown forces TiB — see author_setup §2.1
   for the fallback).

**Verify.**

- [ ] `gcloud projects describe $PROD_PROJECT` returns the project.
- [ ] Budget visible in Billing → Budgets, scoped to `$PROD_PROJECT`.
- [ ] BigQuery query-usage quota set.

**Rollback.** Delete the project (`gcloud projects delete`). The hard
boundary on blast radius is that this project owns no data yet.

---

## 4. Terraform apply — prod

Prod Terraform runs through the `prod-apply` GitHub Environment (access
matrix §2). The first apply creates every resource `terraform/` declares.

```bash syntax-only
# From main, locally.
cd terraform
terraform init -reconfigure
terraform workspace select prod || terraform workspace new prod
terraform plan -var-file=prod.tfvars -out=cutover.tfplan
```

1. Review the plan output. Expected: 69 resources to create (see Session
   15 doc), 0 to change, 0 to destroy.
2. Push a dummy-change PR that triggers the `terraform-apply` workflow
   against `prod-apply`, OR run `terraform apply cutover.tfplan` from your
   own Owner login if the workflow isn't ready yet. (The access matrix
   says CI applies prod; manually applying is the fallback only if CI is
   broken on cutover day.)
3. Approve the `prod-apply` Environment reviewer prompt.

**Verify.**

- [ ] `gcloud projects list --filter="projectId:$PROD_PROJECT"` shows the
  project.
- [ ] `gsutil ls` lists `gs://osp-raw-events-prod`.
- [ ] `bq ls --project_id=$PROD_PROJECT` shows three datasets:
  `osp_raw_prod`, `osp_staging_prod`, `osp_analytics_prod`.
- [ ] `gcloud iam service-accounts list --project=$PROD_PROJECT` shows
  ten prod SAs.
- [ ] `gcloud run jobs list --region=$REGION --project=$PROD_PROJECT`
  shows three jobs (ingest, dbt, language) with placeholder images.
- [ ] `gcloud scheduler jobs list --location=$REGION --project=$PROD_PROJECT`
  shows three jobs, all **paused** (we enable them in stage 8).
- [ ] `gcloud artifacts repositories list --project=$PROD_PROJECT` shows
  two repos (ingest, dbt).

**C10's negative checks.** These prove the kill switch's blast-radius
story isn't just theory.

```bash syntax-only
# The Compute Engine default service account must NOT hold Editor on prod.
# (It's created automatically with APIs; roadmap M7 calls this out.)
gcloud projects get-iam-policy $PROD_PROJECT \
  --flatten="bindings[].members" \
  --filter="bindings.members:compute@developer.gserviceaccount.com AND bindings.role:roles/editor" \
  --format="value(bindings.role)"
# Expected: empty output (no Editor binding).

# The build agent (osp-builder-dev) has no grant on prod. Pick any
# prod resource and prove 403. Example: the raw-events bucket.
gcloud storage ls gs://osp-raw-events-prod \
  --impersonate-service-account=osp-builder-dev@$DEV_PROJECT.iam.gserviceaccount.com
# Expected: 403 PERMISSION_DENIED. (If the command succeeds, STOP — the
# dev identity has been granted on prod somehow; audit before continuing.)
```

**Verify.**

- [ ] Compute Engine default SA has no Editor binding.
- [ ] `osp-builder-dev` gets 403 on prod resources.

**Rollback.** `terraform destroy` (also via `prod-apply`). Dev stays live;
only prod is torn down. Re-run stage 4 after fixing whatever the plan
revealed.

---

## 5. Secrets — hand-populated

Terraform created empty Secret Manager shells (DECISIONS §5 forbids
Terraform holding secret values). You fill them now.

1. **Discord webhook URL.** In your Discord server: **Server Settings →
   Integrations → Webhooks → New Webhook.** Pick the channel, copy the
   URL.
2. **GitHub token.** `gh auth token` gives a PAT scoped to your account;
   use that, or mint a fine-grained token restricted to read-only access
   on public repos (for the language-lookup job).

```bash syntax-only
echo -n "https://discord.com/api/webhooks/..." \
  | gcloud secrets versions add osp_discord_webhook_url_prod \
    --project=$PROD_PROJECT --data-file=-

echo -n "ghp_..." \
  | gcloud secrets versions add osp_github_token_prod \
    --project=$PROD_PROJECT --data-file=-
```

**Verify.**

- [ ] `gcloud secrets versions list osp_discord_webhook_url_prod --project=$PROD_PROJECT`
  shows one `ENABLED` version.
- [ ] Same for `osp_github_token_prod`.

**Rollback.** If a secret value is wrong, add a new version and disable
the old one. Never commit a webhook URL to Git.

---

## 6. Images — build and push

Each Cloud Run job needs its image before the first run. Use the
`main`-triggered deploy workflow if ready, or `gcloud run deploy --source`
as the author if not (DECISIONS §10).

```bash syntax-only
# From repo root, on main, locally.
git switch main
git pull

# Ingest.
gcloud run jobs deploy osp-ingest-prod \
  --source=ingest \
  --project=$PROD_PROJECT --region=$REGION

# dbt runner.
gcloud run jobs deploy osp-dbt-prod \
  --source=dbt \
  --project=$PROD_PROJECT --region=$REGION

# Language lookup.
gcloud run jobs deploy osp-language-prod \
  --source=language_lookup \
  --project=$PROD_PROJECT --region=$REGION
```

**Verify.**

- [ ] Each `gcloud run jobs describe <name> --region=$REGION --project=$PROD_PROJECT`
  shows an image path ending in a real digest, not the Terraform
  placeholder (`us-docker.pkg.dev/cloudrun/container/job:latest`).

**Rollback.** Revert the breaking commit on `main`, re-deploy. Image
history stays in Artifact Registry (keep-2-newest policy).

---

## 7. One manual ingest + backfill + dbt

Prove the pipeline end-to-end before Scheduler is unpaused.

```bash syntax-only
# Trigger one hour of ingest manually. Use a known-good past hour
# (gharchive.org has files going back years; the recent past is safer
# than the last hour, which may still be publishing).
gcloud run jobs execute osp-ingest-prod \
  --project=$PROD_PROJECT --region=$REGION \
  --args="--hour=2026-12-07T10"
```

**Verify ingest.**

- [ ] `gsutil ls gs://osp-raw-events-prod/hour=2026-12-07T10/` shows one
  Parquet file.
- [ ] `bq query --project_id=$PROD_PROJECT --use_legacy_sql=false \
  'SELECT COUNT(*) FROM osp_raw_prod.raw_gharchive_events WHERE event_hour = TIMESTAMP("2026-12-07 10:00:00")'`
  returns rows in the expected 50k-150k range.
- [ ] `bq query ... 'SELECT * FROM osp_raw_prod.raw_ingest_audit WHERE event_hour = TIMESTAMP("2026-12-07 10:00:00")'`
  shows one row, `status = OK`, `lines_read = parquet_rows = rows_loaded`.

**Backfill** (optional on cutover day — the auto-retry rule in contract
§3.3 will backfill naturally once Scheduler is live). If you want a
warmer dashboard from minute one:

```bash syntax-only
# Backfill last 24 hours. The hour-loop retry at the Cloud Run
# entrypoint handles idempotency per contract §3.3.
for i in $(seq 1 24); do
  HOUR=$(date -u -d "$i hours ago" '+%Y-%m-%dT%H')
  gcloud run jobs execute osp-ingest-prod \
    --project=$PROD_PROJECT --region=$REGION \
    --args="--hour=$HOUR"
done
```

**dbt build.**

```bash syntax-only
gcloud run jobs execute osp-dbt-prod \
  --project=$PROD_PROJECT --region=$REGION
```

**Verify dbt.**

- [ ] `bq ls --project_id=$PROD_PROJECT osp_analytics_prod` shows all four
  marts (`mart_trending_repos`, `mart_language_share`,
  `mart_contributor_concentration`, `mart_time_of_day_activity`).
- [ ] `bq query ... 'SELECT COUNT(*) FROM osp_analytics_prod.mart_trending_repos'`
  returns a non-zero count.

**Rollback.** If ingest wrote bad data, `bq rm -t` the partition and
re-run ingest for that hour (idempotent per contract §3.3). If dbt built
bad marts, re-run after fixing the model.

---

## 8. Scheduler — unpause

Terraform created Scheduler jobs in the paused state. Unpause now that
you've proven the pipeline works manually.

```bash syntax-only
for job in osp-ingest-hourly-prod osp-dbt-daily-prod osp-language-weekly-prod; do
  gcloud scheduler jobs resume $job \
    --location=$REGION --project=$PROD_PROJECT
done
```

**Verify.**

- [ ] `gcloud scheduler jobs list --location=$REGION --project=$PROD_PROJECT`
  shows all three as `ENABLED`.
- [ ] Wait until the top of the next hour; check `gcloud run jobs
  executions list --job=osp-ingest-prod --region=$REGION
  --project=$PROD_PROJECT` for a new execution.

**Rollback.** Re-pause: `gcloud scheduler jobs pause <job> --location=$REGION
--project=$PROD_PROJECT`. Fix the problem, unpause.

---

## 9. Alerts — end-to-end

Prove Discord receives a prod alert before the first real failure.

```bash syntax-only
# Fire the test alert policy. The Cloud Monitoring UI's "Test" button
# on the policy fires a synthetic incident that walks the full pipeline
# (policy -> Pub/Sub -> router Cloud Function -> Discord webhook).
# CLI equivalent: publish a test message to the alert topic directly.
echo '{"incident":{"policy_name":"test","state":"open"}}' \
  | base64 \
  | xargs -I{} gcloud pubsub topics publish osp-alerts-prod \
    --project=$PROD_PROJECT --message={}
```

**Verify.**

- [ ] A message appears in the Discord channel within ~30 seconds, with
  the expected severity + policy-name format
  ([ADR 0007](adr/0007-discord-alerts.md) §3).
- [ ] `gcloud functions logs read osp-alerting-router-prod --region=$REGION
  --project=$PROD_PROJECT --limit=5` shows a 2xx-equivalent completion
  (no stack trace).

**Rollback.** If Discord didn't receive it: check the router function
logs for 401/404 (webhook URL wrong — update the secret, redeploy router
if needed); check that the router SA has `secretmanager.secretAccessor`
on the webhook secret (`gcloud secrets get-iam-policy
osp_discord_webhook_url_prod --project=$PROD_PROJECT`).

---

## 10. Dashboard — Streamlit Community Cloud

The dashboard deploys to **Streamlit Community Cloud**
([ADR 0001](adr/0001-tech-stack.md)), not Cloud Run. Community Cloud
clones the repo and runs `dashboard/app.py` on its own infrastructure
for free; the trade-off is that it can't use Workload Identity
Federation, so the app authenticates with a **hand-created SA key**
(the one key-file exception in the project, `docs/security.md` §3.1).

**Step 1 — Create the key for `osp-dashboard-prod`.**

```bash syntax-only
# Terraform already created the SA (service_accounts.tf) and its
# BQ bindings (iam.tf): dataViewer on osp_analytics_prod + jobUser
# on the project. The key is created by hand because keys never
# touch Terraform state (DECISIONS §5).
gcloud iam service-accounts keys create /tmp/osp-dashboard-prod-key.json \
  --iam-account=osp-dashboard-prod@$PROD_PROJECT.iam.gserviceaccount.com \
  --project=$PROD_PROJECT
```

Open `/tmp/osp-dashboard-prod-key.json` in a text editor — you'll
paste the whole file into Streamlit secrets in step 3. **Delete the
local copy as soon as step 3 is done; the key exists in exactly two
places long-term: Google's IAM backend and Streamlit's app secrets.**

**Step 2 — Create the Streamlit Community Cloud app.**

1. Go to <https://share.streamlit.io/>, sign in with the GitHub
   account that owns the repo.
2. **New app** → select repo `$REPO`, branch `main`, main file path
   `dashboard/app.py`.
3. **Advanced settings → Python version:** 3.11 (match `pyproject.toml`).
4. Don't deploy yet — click **Advanced settings → Secrets** next.

**Step 3 — Paste secrets into Streamlit.**

In the Secrets box, paste a TOML document shaped like this (values go
in verbatim; the `gcp_service_account` block holds the entire key
JSON as a TOML sub-table — Streamlit's canonical pattern for GCP SA
keys):

```toml
OSP_DASHBOARD_MODE = "live"
OSP_PROJECT = "oss-pulse-prod-2026"
OSP_DATASET = "osp_analytics_prod"

[gcp_service_account]
type = "service_account"
project_id = "oss-pulse-prod-2026"
# ... every other field from /tmp/osp-dashboard-prod-key.json ...
```

Save. **Then delete `/tmp/osp-dashboard-prod-key.json` locally.**

**Step 4 — Deploy and record the URL.**

Click **Deploy**. Streamlit clones the repo, installs deps from
`pyproject.toml`, and starts the app. First boot is ~2 minutes.

Copy the app URL (looks like `https://<slug>.streamlit.app/`) and
paste it into the **Live dashboard** line of `README.md` as a
follow-up PR after cutover — this closes v1 §1.1 point 1.

**Verify.**

- [ ] App URL returns 200 in a browser.
- [ ] All four charts render against real data; no
  `st.warning("... is unavailable.")` messages.
- [ ] Sanity-check one number by eye: trending-chart top repo should
  match what `bq query` returns.
- [ ] `/tmp/osp-dashboard-prod-key.json` is **deleted**:
  `ls /tmp/osp-dashboard-prod-key.json` returns "No such file."
- [ ] `gcloud iam service-accounts keys list
  --iam-account=osp-dashboard-prod@$PROD_PROJECT.iam.gserviceaccount.com
  --project=$PROD_PROJECT` shows exactly one user-managed key with
  today's date. Diary the 90-day rotation (`docs/security.md` §3).

**Rollback.** In Streamlit Community Cloud's app settings, **delete
the app**. The SA + key remain; revoke the key with
`gcloud iam service-accounts keys delete <KEY_ID>
--iam-account=osp-dashboard-prod@$PROD_PROJECT.iam.gserviceaccount.com`
if the rollback is because of a leak. The pipeline keeps running; the
dashboard is a read-only consumer.

---

## 11. Final checks

- [ ] `v1-cutover-start` tag updated to `v1`:
  ```bash syntax-only
  git tag -a v1 origin/main -m "v1 — oss-pulse live in prod"
  git push origin v1
  ```
- [ ] Session doc for the cutover written (`documentation/SessionNN_YYYYMMDD_cutover.md`),
  including:
  - Which stages went clean, which needed retries, with why.
  - First-hour cost figure from Billing → Cost reports (sanity check
    against the cost_model §8 ceiling).
  - Any `QUESTIONS.md` or `OPEN_LOOPS.md` items the cutover created.
- [ ] `build/agentic` retired:
  ```bash syntax-only
  git push origin --delete build/agentic
  ```
- [ ] Roadmap M7 items all ticked.
- [ ] `docs/roadmap.md` §1.1 "v1 is done when" list ticked end-to-end.

---

## Appendix A — If the whole thing has to be torn down

The nuclear rollback, if the cutover reveals a fundamental problem that
needs days to fix:

1. **Fire the kill switch** on prod: `gcloud pubsub topics publish
   osp-budget-prod --project=$PROD_PROJECT --message='{"costAmount":99,
   "budgetAmount":5}'`. Billing unlinks; everything stops.
2. `terraform destroy` on prod (via `prod-apply`).
3. `gcloud projects delete $PROD_PROJECT` once you're sure nothing is
   needed from it. Deletion is 30-day reversible.
4. Open a revert PR on `main` for the cutover merge. Keep `v1-cutover-start`
   as the marker of where the attempt reached.
5. Fix the problem on `build/agentic` (which you did *not* delete yet —
   see stage 11 — specifically so this path works).

Nothing is irreversible; this runbook's design brief was "every step is
reversible in isolation" (ADR 0002 §4, DECISIONS §9).
