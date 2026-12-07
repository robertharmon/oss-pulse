# IAM bindings. Every row is traceable to a row in access matrix § 4.1
# (dev) or § 4.2 (prod).
#
# **Design choice — `_iam_member`, not `_iam_binding`.** `_iam_binding`
# is authoritative: it replaces the entire member list for a (resource,
# role) pair. That would strip Google-auto-added grants (Cloud Build
# defaults, for example) at apply time. `_iam_member` is scoped to the
# single row and lets Google's auto-grants coexist. The access-matrix ↔
# Terraform diff verifier (B11, deferred to M5) is the source-of-truth
# check, not `_iam_binding`'s strictness.
#
# **Not in this PR:** run-service and run-job IAM bindings (Scheduler's
# `run.invoker` on three run-jobs, and each killswitch SA's
# `run.invoker` on its own service). Those reference Cloud Run
# resources that don't exist in Terraform yet; they land with the
# Cloud Run + Scheduler PR, next in the C5 decomposition.

# ========================================================================
# Dev — access matrix § 4.1
# ========================================================================

# --- Author (owner) ---

resource "google_project_iam_member" "author_owner_dev" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/owner"
  member   = "user:${var.author_email}"
}

# --- osp-builder-dev ---

resource "google_project_iam_member" "builder_dev_bigquery_data_editor" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/bigquery.dataEditor"
  member   = "serviceAccount:${google_service_account.osp_builder_dev.email}"
}

resource "google_project_iam_member" "builder_dev_bigquery_job_user" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.osp_builder_dev.email}"
}

resource "google_storage_bucket_iam_member" "builder_dev_raw_bucket" {
  provider = google.dev
  bucket   = google_storage_bucket.raw_events_dev.name
  role     = "roles/storage.objectUser"
  member   = "serviceAccount:${google_service_account.osp_builder_dev.email}"
}

# --- osp-ci-dev ---

resource "google_project_iam_member" "ci_dev_bigquery_data_editor" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/bigquery.dataEditor"
  member   = "serviceAccount:${google_service_account.osp_ci_dev.email}"
}

resource "google_project_iam_member" "ci_dev_bigquery_job_user" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.osp_ci_dev.email}"
}

# WIF: any workflow in this repo (dev pool) → osp-ci-dev.
resource "google_service_account_iam_member" "ci_dev_wif" {
  provider           = google.dev
  service_account_id = google_service_account.osp_ci_dev.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/${data.google_project.dev.number}/locations/global/workloadIdentityPools/${google_iam_workload_identity_pool.dev.workload_identity_pool_id}/attribute.repository_id/${var.github_repo_id}"
}

# --- osp-killswitch-dev ---

resource "google_project_iam_member" "killswitch_dev_billing_manager" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/billing.projectManager"
  member   = "serviceAccount:${google_service_account.osp_killswitch_dev.email}"
}

resource "google_project_iam_member" "killswitch_dev_browser" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/browser"
  member   = "serviceAccount:${google_service_account.osp_killswitch_dev.email}"
}

resource "google_project_iam_member" "killswitch_dev_serviceusage" {
  provider = google.dev
  project  = var.dev_project_id
  role     = "roles/serviceusage.serviceUsageConsumer"
  member   = "serviceAccount:${google_service_account.osp_killswitch_dev.email}"
}

resource "google_billing_account_iam_member" "killswitch_dev_billing_viewer" {
  provider           = google.dev
  billing_account_id = var.billing_account_id
  role               = "roles/billing.viewer"
  member             = "serviceAccount:${google_service_account.osp_killswitch_dev.email}"
}

# ========================================================================
# Prod — access matrix § 4.2
# ========================================================================

# --- Author (owner) ---

resource "google_project_iam_member" "author_owner_prod" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/owner"
  member   = "user:${var.author_email}"
}

# --- osp-ingest-prod ---

resource "google_storage_bucket_iam_member" "ingest_prod_raw_bucket" {
  provider = google.prod
  bucket   = google_storage_bucket.raw_events_prod.name
  role     = "roles/storage.objectUser"
  member   = "serviceAccount:${google_service_account.osp_ingest_prod.email}"
}

resource "google_bigquery_dataset_iam_member" "ingest_prod_raw_dataset" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.raw_prod.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.osp_ingest_prod.email}"
}

resource "google_project_iam_member" "ingest_prod_bigquery_job_user" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.osp_ingest_prod.email}"
}

# --- osp-dbt-prod ---

resource "google_bigquery_dataset_iam_member" "dbt_prod_raw_viewer" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.raw_prod.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.osp_dbt_prod.email}"
}

resource "google_bigquery_dataset_iam_member" "dbt_prod_staging_editor" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.staging_prod.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.osp_dbt_prod.email}"
}

resource "google_bigquery_dataset_iam_member" "dbt_prod_analytics_editor" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.analytics_prod.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.osp_dbt_prod.email}"
}

resource "google_project_iam_member" "dbt_prod_bigquery_job_user" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.osp_dbt_prod.email}"
}

# --- osp-language-prod (ADR 0006) ---

resource "google_secret_manager_secret_iam_member" "language_prod_github_token" {
  provider  = google.prod
  secret_id = google_secret_manager_secret.github_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.osp_language_prod.email}"
}

resource "google_bigquery_dataset_iam_member" "language_prod_analytics_editor" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.analytics_prod.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.osp_language_prod.email}"
}

resource "google_project_iam_member" "language_prod_bigquery_job_user" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.osp_language_prod.email}"
}

# --- osp-dashboard-prod ---

resource "google_bigquery_dataset_iam_member" "dashboard_prod_analytics_viewer" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.analytics_prod.dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.osp_dashboard_prod.email}"
}

resource "google_project_iam_member" "dashboard_prod_bigquery_job_user" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.osp_dashboard_prod.email}"
}

# --- osp-build-prod ---

resource "google_project_iam_member" "build_prod_run_builder" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/run.builder"
  member   = "serviceAccount:${google_service_account.osp_build_prod.email}"
}

# --- osp-deploy-prod ---

resource "google_project_iam_member" "deploy_prod_run_source_developer" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/run.sourceDeveloper"
  member   = "serviceAccount:${google_service_account.osp_deploy_prod.email}"
}

resource "google_project_iam_member" "deploy_prod_serviceusage" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/serviceusage.serviceUsageConsumer"
  member   = "serviceAccount:${google_service_account.osp_deploy_prod.email}"
}

resource "google_service_account_iam_member" "deploy_prod_act_as_ingest" {
  provider           = google.prod
  service_account_id = google_service_account.osp_ingest_prod.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.osp_deploy_prod.email}"
}

resource "google_service_account_iam_member" "deploy_prod_act_as_dbt" {
  provider           = google.prod
  service_account_id = google_service_account.osp_dbt_prod.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.osp_deploy_prod.email}"
}

resource "google_service_account_iam_member" "deploy_prod_act_as_language" {
  provider           = google.prod
  service_account_id = google_service_account.osp_language_prod.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.osp_deploy_prod.email}"
}

resource "google_service_account_iam_member" "deploy_prod_act_as_build" {
  provider           = google.prod
  service_account_id = google_service_account.osp_build_prod.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.osp_deploy_prod.email}"
}

# --- osp-tf-plan-prod ---

resource "google_project_iam_member" "tf_plan_prod_viewer" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/viewer"
  member   = "serviceAccount:${google_service_account.osp_tf_plan_prod.email}"
}

resource "google_project_iam_member" "tf_plan_prod_security_reviewer" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/iam.securityReviewer"
  member   = "serviceAccount:${google_service_account.osp_tf_plan_prod.email}"
}

resource "google_storage_bucket_iam_member" "tf_plan_prod_state_bucket" {
  provider = google.prod
  bucket   = var.terraform_state_bucket_name
  role     = "roles/storage.objectViewer"
  member   = "serviceAccount:${google_service_account.osp_tf_plan_prod.email}"
}

# --- osp-tf-apply-prod ---

resource "google_project_iam_member" "tf_apply_prod_editor" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/editor"
  member   = "serviceAccount:${google_service_account.osp_tf_apply_prod.email}"
}

resource "google_project_iam_member" "tf_apply_prod_security_admin" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/iam.securityAdmin"
  member   = "serviceAccount:${google_service_account.osp_tf_apply_prod.email}"
}

resource "google_storage_bucket_iam_member" "tf_apply_prod_state_bucket" {
  provider = google.prod
  bucket   = var.terraform_state_bucket_name
  role     = "roles/storage.objectAdmin"
  member   = "serviceAccount:${google_service_account.osp_tf_apply_prod.email}"
}

# --- WIF principal-sets (prod) ---

resource "google_service_account_iam_member" "tf_plan_prod_wif" {
  provider           = google.prod
  service_account_id = google_service_account.osp_tf_plan_prod.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/${data.google_project.prod.number}/locations/global/workloadIdentityPools/${google_iam_workload_identity_pool.prod.workload_identity_pool_id}/attribute.gh_env/prod-plan"
}

resource "google_service_account_iam_member" "tf_apply_prod_wif" {
  provider           = google.prod
  service_account_id = google_service_account.osp_tf_apply_prod.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/${data.google_project.prod.number}/locations/global/workloadIdentityPools/${google_iam_workload_identity_pool.prod.workload_identity_pool_id}/attribute.gh_env/prod-apply"
}

resource "google_service_account_iam_member" "deploy_prod_wif" {
  provider           = google.prod
  service_account_id = google_service_account.osp_deploy_prod.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/projects/${data.google_project.prod.number}/locations/global/workloadIdentityPools/${google_iam_workload_identity_pool.prod.workload_identity_pool_id}/attribute.gh_env/prod-deploy"
}

# --- osp-killswitch-prod ---

resource "google_project_iam_member" "killswitch_prod_billing_manager" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/billing.projectManager"
  member   = "serviceAccount:${google_service_account.osp_killswitch_prod.email}"
}

resource "google_project_iam_member" "killswitch_prod_browser" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/browser"
  member   = "serviceAccount:${google_service_account.osp_killswitch_prod.email}"
}

resource "google_project_iam_member" "killswitch_prod_serviceusage" {
  provider = google.prod
  project  = var.prod_project_id
  role     = "roles/serviceusage.serviceUsageConsumer"
  member   = "serviceAccount:${google_service_account.osp_killswitch_prod.email}"
}

resource "google_billing_account_iam_member" "killswitch_prod_billing_viewer" {
  provider           = google.prod
  billing_account_id = var.billing_account_id
  role               = "roles/billing.viewer"
  member             = "serviceAccount:${google_service_account.osp_killswitch_prod.email}"
}

# --- Alerting pipeline (ADR 0007, C5 part 8a) ---

# Cloud Monitoring's notification service agent posts the alert JSON to
# the Pub/Sub topic. The service agent lives at
# `service-<project-number>@gcp-sa-monitoring-notification.iam.gserviceaccount.com`.
# Granted here with `google_pubsub_topic_iam_member` scoped to the one
# topic (not project-wide pubsub.publisher).
resource "google_pubsub_topic_iam_member" "monitoring_publishes_alerts" {
  provider = google.prod
  topic    = google_pubsub_topic.alerts.name
  role     = "roles/pubsub.publisher"
  member   = "serviceAccount:service-${data.google_project.prod.number}@gcp-sa-monitoring-notification.iam.gserviceaccount.com"
}

# osp-alert-router-prod reads the Discord webhook URL via --set-secrets
# at function startup. The decision ADR 0007 left open — secretAccessor
# vs deploy-time env var — resolves to secretAccessor here because
# --set-secrets mounts the Secret Manager value into an env var at
# cold-start without the URL ever appearing in the deploy command.
resource "google_secret_manager_secret_iam_member" "alert_router_discord_webhook" {
  provider  = google.prod
  secret_id = google_secret_manager_secret.discord_webhook_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.osp_alert_router_prod.email}"
}

# Deploy SA needs serviceAccountUser on the router SA so `gcloud
# functions deploy --service-account=osp-alert-router-prod@...` works.
# Same mechanical pattern as the ingest/dbt/language rows above.
resource "google_service_account_iam_member" "deploy_prod_act_as_alert_router" {
  provider           = google.prod
  service_account_id = google_service_account.osp_alert_router_prod.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.osp_deploy_prod.email}"
}
