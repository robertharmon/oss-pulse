# Cloud Scheduler jobs. Three prod triggers matching
# [ADR 0003](../docs/adr/0003-ingest-and-build-as-cloud-run-jobs.md)
# (ingest + dbt) and
# [ADR 0006](../docs/adr/0006-language-lookup.md) (language-lookup).
#
# Each job calls the Cloud Run v2 API's `:run` endpoint on the target
# run-job with OAuth. The Scheduler SA (`osp-scheduler-prod`) holds
# `roles/run.invoker` on each run-job — bindings landed below alongside
# the Scheduler jobs so a reader doesn't have to cross-reference
# `iam.tf`.
#
# **`retry_count: 0`** on every job per
# [ADR 0003](../docs/adr/0003-ingest-and-build-as-cloud-run-jobs.md)
# § 1: a Scheduler retry would start a second concurrent execution. The
# jobs' own retry logic (ingest's in-run, dbt's catch-up window,
# language's weekly re-scan) is where retries belong.
#
# **`time_zone: Etc/UTC`** on every job — the project's scheduling is
# all UTC-aligned (contract § 2, DECISIONS § 2 single-region).
#
# **Scheduler slot accounting:** three jobs, 3-of-3 free tier
# (cost_model § 3). No dev Scheduler jobs; dev runs are the author's
# hand-started executions.
#
# **`paused = true` with `ignore_changes = [paused]`** on every job:
# the cutover runbook (stage 8) expects jobs to come up paused so the
# author can prove the pipeline with a manual run before Scheduler
# starts firing. After the author unpauses at cutover, Terraform must
# NOT fight that change on subsequent applies — hence the lifecycle
# ignore. Same pattern as the Cloud Run jobs' `ignore_changes` on
# image + env.

locals {
  # Cloud Run v2 API endpoint for run-job executions. Both dev and
  # prod would use the same template; Scheduler only exists in prod.
  run_jobs_api_run_uri_template = "https://${var.region}-run.googleapis.com/v2/projects/${var.prod_project_id}/locations/${var.region}/jobs/%s:run"
}

# --- Hourly ingest ---

resource "google_cloud_scheduler_job" "osp_ingest_hourly" {
  provider    = google.prod
  name        = "osp-ingest-hourly"
  region      = var.region
  schedule    = "15 * * * *" # per ADR 0003 § 2 — 10 min after files go live
  time_zone   = "Etc/UTC"
  description = "Hourly trigger for osp-ingest-prod (ADR 0003)."
  paused      = true

  retry_config {
    retry_count = 0
  }

  http_target {
    uri         = format(local.run_jobs_api_run_uri_template, google_cloud_run_v2_job.osp_ingest_prod.name)
    http_method = "POST"

    oauth_token {
      service_account_email = google_service_account.osp_scheduler_prod.email
    }
  }

  lifecycle {
    ignore_changes = [paused]
  }
}

# --- Daily dbt ---

resource "google_cloud_scheduler_job" "osp_dbt_daily" {
  provider    = google.prod
  name        = "osp-dbt-daily"
  region      = var.region
  schedule    = "30 1 * * *" # per cost_model § 8.1 — 01:30 UTC
  time_zone   = "Etc/UTC"
  description = "Daily trigger for osp-dbt-prod (ADR 0003, cost_model § 8.1)."
  paused      = true

  retry_config {
    retry_count = 0
  }

  http_target {
    uri         = format(local.run_jobs_api_run_uri_template, google_cloud_run_v2_job.osp_dbt_prod.name)
    http_method = "POST"

    oauth_token {
      service_account_email = google_service_account.osp_scheduler_prod.email
    }
  }

  lifecycle {
    ignore_changes = [paused]
  }
}

# --- Weekly language lookup (ADR 0006) ---

resource "google_cloud_scheduler_job" "osp_language_weekly" {
  provider    = google.prod
  name        = "osp-language-weekly"
  region      = var.region
  schedule    = "0 2 * * 1" # per ADR 0006 § 1 — Mondays 02:00 UTC
  time_zone   = "Etc/UTC"
  description = "Weekly trigger for osp-language-prod (ADR 0006)."
  paused      = true

  retry_config {
    retry_count = 0
  }

  http_target {
    uri         = format(local.run_jobs_api_run_uri_template, google_cloud_run_v2_job.osp_language_prod.name)
    http_method = "POST"

    oauth_token {
      service_account_email = google_service_account.osp_scheduler_prod.email
    }
  }

  lifecycle {
    ignore_changes = [paused]
  }
}

# --- Scheduler → run.invoker on each run-job (access matrix § 4.2) ---
#
# These are the three IAM rows the IAM PR (PR #96) deferred because
# the run-jobs they reference didn't exist in Terraform yet. Now they
# do; the bindings land alongside their target resources so a reviewer
# doesn't have to jump files.

resource "google_cloud_run_v2_job_iam_member" "scheduler_invokes_ingest" {
  provider = google.prod
  name     = google_cloud_run_v2_job.osp_ingest_prod.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.osp_scheduler_prod.email}"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_invokes_dbt" {
  provider = google.prod
  name     = google_cloud_run_v2_job.osp_dbt_prod.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.osp_scheduler_prod.email}"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_invokes_language" {
  provider = google.prod
  name     = google_cloud_run_v2_job.osp_language_prod.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.osp_scheduler_prod.email}"
}
