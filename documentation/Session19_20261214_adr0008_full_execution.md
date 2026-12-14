# Session 19 — ADR 0008 Dev-Side Full Execution

**Date:** 2026-12-14
**Status:** Complete
**Focus:** Executed ADR 0008 end-to-end on the dev side. From a committed `.terraform.lock.hcl` through eight implementation-plan steps, every Session 09 manually-created dev resource is now in Terraform state and every dev resource declared in `terraform/*.tf` either exists in GCP under Terraform's management or is deferred to a documented later step. Dev datasets created — the big unblock for M3 BQ-adapter work, M4 language-lookup sub-item (b), and D2.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [ADR 0008 Amendment — HCSEC-2026-64 Dec 11 Update](#3-adr-0008-amendment--hcsec-2026-64-dec-11-update)
4. [State Bucket and Backend](#4-state-bucket-and-backend)
5. [Terraform Fixes Driven by Session 09 Drift](#5-terraform-fixes-driven-by-session-09-drift)
6. [ADR 0008 §Implementation Plan — Steps 3 through 8](#6-adr-0008-implementation-plan--steps-3-through-8)
7. [What Got Unblocked](#7-what-got-unblocked)
8. [Files Changed](#8-files-changed)

---

## 1. Overview

ADR 0008 (proposed 2026-12-09) committed to adopting Session 09's manually-created dev resources into Terraform state via `terraform import`, keeping Terraform ownership of both dev and prod in a single module. Execution had been gated on HCSEC-2026-64 clearing. This session cleared the gate and ran every step of the §Implementation plan dev-side, ending with ADR 0008's status flipped to **Accepted**.

Scope executed in one day: 12 PRs merged. **Three** were Terraform fixes (prod project data-source gating with a sentinel, `wif_pool_id` default, `wif_provider_id` default) that surfaced only when real `terraform plan` / `terraform import` ran against dev for the first time. **Eight** were ADR 0008 step-completion docs (one per step). **One** was the HCSEC Dec-11 amendment that unblocked execution.

Headline outcome: **first real `terraform apply` against dev** (ADR 0008 Alternative-A goal from 2026-12-09 reached), and dev BigQuery datasets now exist — the chokepoint that was blocking M3 s2, M3 `raw_ingest_audit` BQ wrapper, M4 language-lookup (b), and D2 is gone.

## 2. Motivation and Context

### Problem

Entering this session, the project was in a stuck state:

- Terraform code declared both dev and prod resources (Sessions 13–15), but `terraform apply` had never run against either.
- Session 09's dev resources (SAs, bucket, WIF pool, kill-switch function, IAM bindings) existed in GCP but weren't in Terraform state.
- A naive `terraform apply` against dev would have failed on "already exists" errors or destroyed Session 09's work and recreated it — which, for the WIF pool specifically, would have invalidated CI's existing GitHub Actions trust.
- The pause on `terraform init` imposed by HCSEC-2026-64 (Dec 5–10) kept the state anchored to "code in repo, nothing applied."
- Downstream M3/M4/D2 work was waiting on dev datasets, which couldn't exist until Terraform ran.

### Approach

ADR 0008 laid out the architecture: single module, two provider aliases, dev adoption via `terraform import`, state in a hand-created bucket. This session executed that plan step by step, one PR per step, each with a drift check and (where needed) a targeted `terraform apply` to reconcile.

### Prior Art

- **Session 09** (2026-12-01) — created the dev project and its initial resources manually via `gcloud` / `bq`. This session's imports adopt that work.
- **Sessions 13–15** (2026-12-07) — landed the Terraform scaffold (`terraform/` directory, 69 resources declared across both environments). Those sessions didn't run `terraform apply`; CI only did `fmt` + `validate -backend=false`.
- **Session 18** (2026-12-09) — authored ADR 0008 (Proposed). Execution deferred pending HCSEC-2026-64 clearing.

## 3. ADR 0008 Amendment — HCSEC-2026-64 Dec 11 Update

HashiCorp's Dec 11 bulletin narrowed the incident's scope to **HCP Terraform** (hosted). Open-source Terraform CLI, `releases.hashicorp.com`, and HashiCorp-maintained providers (AWS, Azure, GCP) were verified not impacted. The Signore1 signing key was not compromised. The earlier Aikido signing-key claim (which ADR 0008's Context cited) was uncorroborated by HashiCorp's own reporting.

**PR 1** amended ADR 0008:
- Header status subtitle: execution gated on committing a lock file, not on a HashiCorp "safe to resume" statement.
- §Context and §Execution timing: dropped the HashiCorp gate, kept the lock-file gate.
- Change log entry 2026-12-14.
- Cascaded to `CLAUDE.md` current-phase paragraph.

## 4. State Bucket and Backend

### 4.1 Lock file

**PR 2** — produced `.terraform.lock.hcl` via `terraform init` + `terraform providers lock` in Cloud Shell. Pinned `hashicorp/google 6.50.0` with checksums for `linux_amd64` / `darwin_amd64` / `darwin_arm64` / `windows_amd64` so Cloud Shell, CI, author's Windows machine, and future contributors all pass the checksum check.

`terraform/README.md` updated with a provider-upgrade workflow.

### 4.2 State bucket decision — Option A

ADR 0008's design named `osp-terraform-state` with IAM bindings referencing `osp-tf-plan-prod` and `osp-tf-apply-prod` — both prod-project SAs. But prod doesn't exist until cutover, and ADR 0008 needed a backend **now** for the dev-import PRs. Three options surfaced:

- **A** — Host state in the dev project during the build-out; migrate to prod at cutover. One-time `gsutil` rename + `terraform init -reconfigure`.
- **B** — New "ops" project owning the state bucket. Cleaner blast radius, but one more GCP project to create, bill, and kill-switch.
- **C** — Keep state local during the build-out, switch to gcs only at cutover. Simplest, but defeats the "prove the apply flow against dev" purpose — CI's plan couldn't share state with the author's Cloud Shell.

**Chose A.** Rationale: dev's existing kill switch bounds blast radius, a third project is extra ceremony for one-person operations, and the cutover migration is a scripted one-liner. Added a new §Cutover migration section to ADR 0008 recording the decision and the migration steps.

### 4.3 Bucket creation and backend wiring

**PR 3** — authored by hand in Cloud Shell:

```bash
gcloud storage buckets create gs://osp-terraform-state \
  --project=oss-pulse-dev-2026 --location=us-central1
gsutil versioning set on gs://osp-terraform-state
gsutil ubla set on gs://osp-terraform-state
gsutil pap set enforced gs://osp-terraform-state
gsutil lifecycle set /tmp/state-lifecycle.json gs://osp-terraform-state  # keep 10 noncurrent versions
```

**Important gotcha**: `gcloud storage buckets update --versioning` / `--uniform-bucket-level-access` / `--public-access-prevention` are silently no-ops on this Cloud Shell gcloud version. `gsutil`'s equivalent commands (`gsutil versioning set on`, `gsutil ubla set on`, `gsutil pap set enforced`) worked reliably. Future Cloud Shell infra work should prefer `gsutil` for these specific settings until the gcloud regression clears.

Then the PR added `terraform/backend.tf` wiring `backend "gcs"` at `bucket = "osp-terraform-state"`, `prefix = "oss-pulse"`. Author ran `terraform init` in Cloud Shell, which reported "Successfully configured the backend 'gcs'!" — first state file in the bucket. FOUNDATION_BACKLOG C3 closed.

## 5. Terraform Fixes Driven by Session 09 Drift

Three Terraform code fixes landed as their own PRs during the execution, each surfaced by a `terraform import` or `terraform plan` failing in a specific way:

### 5.1 Prod project data source gating (PR 5)

First attempt at importing `osp-builder-dev` failed with:

```
Error: Error when reading or editing Project "oss-pulse-prod-tbd": googleapi:
Error 403: Cloud Resource Manager API has not been used in project
oss-pulse-dev-2026 before or it is disabled.
```

Two blockers: (1) Cloud Resource Manager API disabled on dev (one-command fix: `gcloud services enable cloudresourcemanager.googleapis.com`), and (2) `data.google_project.prod` refreshes on every plan/import and fails because `oss-pulse-prod-tbd` (our placeholder) doesn't exist. Session 14's Terraform assumed both projects would always exist.

Fix: added a sentinel-gated `count` on the prod data source:

```hcl
data "google_project" "prod" {
  provider   = google.prod
  project_id = var.prod_project_id
  count      = var.prod_project_id == "oss-pulse-prod-tbd" ? 0 : 1
}

locals {
  prod_project_number = length(data.google_project.prod) > 0
    ? data.google_project.prod[0].number
    : "PROD-PROJECT-TBD"
}
```

All five downstream references to `data.google_project.prod.number` (4 in `iam.tf` for WIF principal-sets; 1 in `outputs.tf`) switched to `local.prod_project_number`. When `prod_project_id` is set to its real value at cutover, the data source wakes up and the local resolves to the real project number on the next plan.

### 5.2 WIF pool ID default (PR 6)

Session 09 created the dev WIF pool with ID `github`. Terraform's `var.wif_pool_id` defaulted to `oss-pulse-gh`. Leaving the mismatch would make every future plan show destroy+recreate on the pool, invalidating all GitHub Actions trust the moment someone applied it.

Fix: changed default from `oss-pulse-gh` → `github`. Variable description updated with the rationale.

### 5.3 WIF provider ID default (PR 7)

Same pattern: Session 09's provider ID was `github-oidc`, Terraform's `var.wif_provider_id` defaulted to `github`.

Fix: changed default from `github` → `github-oidc`.

## 6. ADR 0008 §Implementation Plan — Steps 3 through 8

Each step landed as its own doc PR flipping the step from pending to done. The imports themselves aren't code changes — they modify state in the gcs backend — so the PRs recorded the outcome rather than carrying diffs.

### Step 3 — Import PR 1: dev SAs (PR 4)

Three imports, then one `terraform apply -target=…` to reconcile Session 09's ad-hoc display_names and missing descriptions:

| Terraform address | Drift reconciled |
|---|---|
| `google_service_account.osp_builder_dev` | display_name + description |
| `google_service_account.osp_ci_dev` | display_name + description |
| `google_service_account.osp_killswitch_dev` | display_name + description |

**First real `terraform apply` against dev.** In-place updates — no destroy / recreate — so WIF trust on `osp-ci-dev` and killswitch history on `osp-killswitch-dev` preserved. FOUNDATION_BACKLOG C10 closed.

### Step 4 — Import PR 2: dev bucket (PR 8)

**Finding during execution:** ADR 0008's import table listed `google_cloudfunctions2_function.osp_killswitch_dev` for import, but `killswitch.tf`'s header comment (Session 13 PR #96) deliberately leaves the function **out** of Terraform because `gcloud functions deploy --gen2` reshapes `build_config` on every invocation. ADR 0008 (2026-12-09) was written with a stale assumption.

Amendment landed in PR 8 (an earlier amendment PR, 2026-12-14) removing the function from the import table and correcting the bucket's resource address from preliminary `osp_raw_events_dev` → actual `raw_events_dev`.

Then the bucket import itself:

| Terraform address | Drift reconciled |
|---|---|
| `google_storage_bucket.raw_events_dev` | labels (`app` / `component` / `env` / `managed_by`) + soft-delete off (`604800 -> 0`) |

### Step 4a — Import PR 2a: gcf-artifacts dev (PR 9)

Surfaced during Step 4's plan: `google_artifact_registry_repository.gcf_artifacts_dev` showed as "will be created" even though Session 09's `./deploy.sh deploy ... dev simulate` had auto-provisioned the `gcf-artifacts` repo. ADR 0008's original import table didn't list it. Added as new Step 4a and imported.

Drift reconciled: description, labels, two cleanup policies (KEEP 2 newest, DELETE older).

The sibling `cloud-run-source-deploy` dev repo is correctly deferred to Step 4b — it auto-provisions on first `gcloud run jobs deploy --source` against dev (M3 s2 deploy).

### Step 5 — Import PR 3: dev WIF pool + provider (PR 10)

Two imports (after PRs 6 + 7 fixed the ID defaults):

| Terraform address | Drift reconciled |
|---|---|
| `google_iam_workload_identity_pool.dev` | description + display_name |
| `google_iam_workload_identity_pool_provider.dev_github` | description + display_name + `attribute.gh_env = assertion.environment` mapping (additive — prod's GitHub Environment gating will use it; harmless for dev) |

### Step 6 — Import PR 4: 11 dev IAM bindings (PR 11)

Largest batch of the day — but **zero drift**. Session 09's bindings matched Terraform's declarations exactly, so no targeted `-apply` was needed. All eleven imported in one pass:

| Resource | Role |
|---|---|
| `google_project_iam_member.author_owner_dev` | `roles/owner` |
| `google_project_iam_member.builder_dev_bigquery_data_editor` | `roles/bigquery.dataEditor` |
| `google_project_iam_member.builder_dev_bigquery_job_user` | `roles/bigquery.jobUser` |
| `google_storage_bucket_iam_member.builder_dev_raw_bucket` | `roles/storage.objectUser` |
| `google_project_iam_member.ci_dev_bigquery_data_editor` | `roles/bigquery.dataEditor` |
| `google_project_iam_member.ci_dev_bigquery_job_user` | `roles/bigquery.jobUser` |
| `google_service_account_iam_member.ci_dev_wif` | `roles/iam.workloadIdentityUser` |
| `google_project_iam_member.killswitch_dev_billing_manager` | `roles/billing.projectManager` |
| `google_project_iam_member.killswitch_dev_browser` | `roles/browser` |
| `google_project_iam_member.killswitch_dev_serviceusage` | `roles/serviceusage.serviceUsageConsumer` |
| `google_billing_account_iam_member.killswitch_dev_billing_viewer` | `roles/billing.viewer` |

### Step 7 — Dev apply 1: datasets (PR 12)

One import + two creates:

| Terraform address | Action | Drift reconciled |
|---|---|---|
| `google_bigquery_dataset.analytics_dev` | import | 7-day expiration + labels (dbt's hello-world created it bare in Session 10) |
| `google_bigquery_dataset.raw_dev` | create | n/a |
| `google_bigquery_dataset.staging_dev` | create | n/a |

**First dev resources Terraform *created* (not just adopted).** `bq ls` confirmed all three.

### Step 8 — Dev apply 2: remaining (PR 13)

Final two dev-aliased resources:

| Terraform address | Drift reconciled |
|---|---|
| `google_pubsub_topic.budget_dev` | labels |
| `google_cloud_run_service_iam_member.killswitch_dev_self_invoker` | zero drift |

Final dev plan: **0 changes, 0 destroys**. ADR 0008 status flipped `Proposed` → `Accepted`.

## 7. What Got Unblocked

Before this session: M3 s2 (BQ load jobs), M3 `raw_ingest_audit` BQ wrapper, M4 language-lookup sub-item (b) (BQ swap integration), D2 (hello-world dbt model) — all blocked on dev BigQuery datasets not existing. After this session: all four buildable.

Not unblocked yet: CI's `terraform plan` against the new state bucket. `osp-ci-dev` doesn't have `storage.objectViewer` on `osp-terraform-state` yet (IAM for the state bucket was designed with prod-SAs in mind). Follow-up PR will add dev-SA state-bucket grants.

## 8. Files Changed

### Modified (across 13 PRs)

| File | Change |
|---|---|
| `docs/adr/0008-terraform-for-dev-and-prod-via-import.md` | HCSEC Dec-11 update; §Cutover migration (Option A) added; import table corrected (killswitch function removed, bucket address fixed); step-by-step "Done 2026-12-14" entries on steps 3–8; status flipped to Accepted. |
| `CLAUDE.md` | Current-phase Terraform bullet points at the lock-file gate (not the HashiCorp advisory). |
| `FOUNDATION_BACKLOG.md` | C3 and C10 closed; eight 2026-12-14 change-log entries tracking each ADR 0008 step. |
| `docs/access_matrix.md` | §3 note that state bucket is dev-hosted during the build-out. |
| `terraform/README.md` | Status line reflects lock-file + backend wired. Added provider-upgrade workflow. |
| `terraform/main.tf` | `data.google_project.prod` gated by sentinel; `locals.prod_project_number` added. |
| `terraform/iam.tf` | 4× `data.google_project.prod.number` → `local.prod_project_number`. |
| `terraform/outputs.tf` | `prod_project_number` output routes through local. |
| `terraform/variables.tf` | `wif_pool_id` default `oss-pulse-gh` → `github`; `wif_provider_id` default `github` → `github-oidc`. |

### Created

| File | Purpose |
|---|---|
| `terraform/.terraform.lock.hcl` | Pins `hashicorp/google 6.50.0` across 4 platforms. |
| `terraform/backend.tf` | `backend "gcs"` wiring at `osp-terraform-state` (dev-hosted, migrates at cutover). |

### Live infrastructure changed (not in git)

| Resource | Change |
|---|---|
| `gs://osp-terraform-state` | Created by hand in dev project. Versioning on; UBLA on (locks 2027-03-14); PAP enforced; lifecycle keeps 10 noncurrent versions. |
| `osp_raw_dev`, `osp_staging_dev` BigQuery datasets | Created by Terraform. 7-day table expiration, `us-central1`. |
| 3 dev SAs, 1 bucket, 1 AR repo, 1 WIF pool + provider, 11 IAM bindings, 1 Pub/Sub topic, 1 Cloud Run IAM binding | All now Terraform-managed (imported). Session 09 drift reconciled on 6 of them via targeted `terraform apply`. |
| `cloudresourcemanager.googleapis.com` on `oss-pulse-dev-2026` | Enabled (was disabled). |
