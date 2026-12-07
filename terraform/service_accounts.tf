# Service accounts (identities only, no grants). Thirteen resources
# matching the access matrix § 2 principal table: three in dev, ten in
# prod. Grants for each (access matrix § 4.1 / § 4.2 rows), Cloud Run
# attachments, Scheduler invoker edges, and WIF principal-set bindings
# all land in follow-up PRs — this PR is identities only so later IAM
# work can reference the resources without forward declarations.
#
# No keys are created. GitHub Actions uses Workload Identity Federation
# (access matrix § 2), Cloud Run jobs use their attached identity
# (access matrix § 4.2), and the agent machine holds no GCP credential
# ([ADR 0004](../docs/adr/0004-no-bot-identities-author-in-the-loop.md)).
# The sole exception — the Streamlit dashboard key — is created by hand
# in Cloud Shell and never touches Terraform state (DECISIONS § 5,
# security § 3.1). It still needs the `osp-dashboard-prod` SA to exist
# as a target, which this PR provides.
#
# `google_service_account` doesn't support labels; cost_model § 10's
# labels story reaches resources the SAs own, not the SAs themselves.
#
# Terraform resource names use underscores (HCL requirement); the GCP
# `account_id` carries the real hyphenated name.

# --- Dev ----------------------------------------------------------------

resource "google_service_account" "osp_builder_dev" {
  provider     = google.dev
  account_id   = "osp-builder-dev"
  display_name = "oss-pulse builder (dev)"
  description  = "Attached identity for the dev Cloud Run jobs' first test runs. Reads and writes dev BigQuery datasets and the dev raw-events bucket; no user impersonates it (ADR 0004). Grants: access matrix § 4.1."
}

resource "google_service_account" "osp_ci_dev" {
  provider     = google.dev
  account_id   = "osp-ci-dev"
  display_name = "oss-pulse CI (dev)"
  description  = "GitHub Actions PR checks that need real BigQuery. Reached via Workload Identity Federation; loads fixtures into per-PR throwaway datasets. Grants: access matrix § 4.1."
}

resource "google_service_account" "osp_killswitch_dev" {
  provider     = google.dev
  account_id   = "osp-killswitch-dev"
  display_name = "oss-pulse kill switch (dev)"
  description  = "Billing kill-switch Cloud Run function in dev. Unlinks billing when the budget is crossed (DECISIONS § 1). Grants: access matrix § 4.1."
}

# --- Prod ---------------------------------------------------------------

resource "google_service_account" "osp_ingest_prod" {
  provider     = google.prod
  account_id   = "osp-ingest-prod"
  display_name = "oss-pulse ingest (prod)"
  description  = "Runtime identity for the hourly ingest Cloud Run job. Writes the prod raw-events bucket and raw dataset; reads nothing else. Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_dbt_prod" {
  provider     = google.prod
  account_id   = "osp-dbt-prod"
  display_name = "oss-pulse dbt (prod)"
  description  = "Runtime identity for the daily dbt Cloud Run job. Reads raw, writes staging and analytics, via BigQuery only (never GCS). Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_language_prod" {
  provider     = google.prod
  account_id   = "osp-language-prod"
  display_name = "oss-pulse language lookup (prod)"
  description  = "Runtime identity for the weekly language-lookup Cloud Run job (ADR 0006). Reads the GitHub token from Secret Manager and writes repo_primary_language. Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_scheduler_prod" {
  provider     = google.prod
  account_id   = "osp-scheduler-prod"
  display_name = "oss-pulse scheduler (prod)"
  description  = "Cloud Scheduler's identity when invoking the ingest, dbt and language-lookup jobs. Holds run.invoker on each run-job; nothing else. Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_dashboard_prod" {
  provider     = google.prod
  account_id   = "osp-dashboard-prod"
  display_name = "oss-pulse dashboard (prod)"
  description  = "Streamlit Community Cloud's identity for reading marts. The one key-file exception in the project (security § 3.1): key created by hand, rotated every 90 days, never in Terraform state. Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_build_prod" {
  provider     = google.prod
  account_id   = "osp-build-prod"
  display_name = "oss-pulse Cloud Build (prod)"
  description  = "Cloud Build's identity when building Cloud Run source deploys. Replaces the Compute Engine default service account, which gets broad editor by default (access matrix § 7). Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_deploy_prod" {
  provider     = google.prod
  account_id   = "osp-deploy-prod"
  display_name = "oss-pulse deploy (prod)"
  description  = "Service deploys from the prod-deploy GitHub Environment. gcloud run jobs deploy --source needs serviceAccountUser on the runtime identities, and the author's review on every deploy. Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_tf_plan_prod" {
  provider     = google.prod
  account_id   = "osp-tf-plan-prod"
  display_name = "oss-pulse Terraform plan (prod)"
  description  = "terraform plan from the prod-plan GitHub Environment. Reads every resource's state plus IAM policies via iam.securityReviewer; never writes. Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_tf_apply_prod" {
  provider     = google.prod
  account_id   = "osp-tf-apply-prod"
  display_name = "oss-pulse Terraform apply (prod)"
  description  = "terraform apply from the prod-apply GitHub Environment. Effectively Owner in prod (editor + iam.securityAdmin); guarded by prod-apply's main-only + author-approval protection (access matrix § 2). Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_killswitch_prod" {
  provider     = google.prod
  account_id   = "osp-killswitch-prod"
  display_name = "oss-pulse kill switch (prod)"
  description  = "Billing kill-switch Cloud Run function in prod. Same shape as osp-killswitch-dev; different project. Grants: access matrix § 4.2."
}

resource "google_service_account" "osp_alert_router_prod" {
  provider     = google.prod
  account_id   = "osp-alert-router-prod"
  display_name = "oss-pulse alert router (prod)"
  description  = "Runtime identity for the Discord alert-router Cloud Run function (ADR 0007). Reads the webhook URL from osp_discord_webhook_url via --set-secrets at startup. Grants: access matrix § 4.2."
}
