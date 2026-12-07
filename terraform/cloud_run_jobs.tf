# Cloud Run jobs. Three prod jobs matching [ADR 0003](../docs/adr/0003-ingest-and-build-as-cloud-run-jobs.md)
# (ingest + dbt) and [ADR 0006](../docs/adr/0006-language-lookup.md)
# (language-lookup). Each attaches its runtime SA from
# `service_accounts.tf`.
#
# **Placeholder image.** Each job's container needs a real image to
# function. DECISIONS § 10 says deploys run via `gcloud run jobs deploy
# --source` (Cloud Build builds the image, pushes to Artifact Registry,
# deploys the job). The first real deploy replaces this placeholder.
# `lifecycle.ignore_changes` keeps subsequent `--source` deploys from
# drifting the Terraform state — the image is deploy-managed, not
# Terraform-managed.
#
# **Cadence, timeout, retries** per [ADR 0003](../docs/adr/0003-ingest-and-build-as-cloud-run-jobs.md)
# § 1 and [ADR 0006](../docs/adr/0006-language-lookup.md) § 1:
# - Ingest: 15-minute task timeout, 1 vCPU / 1 GiB.
# - dbt: 60-minute task timeout, 1 vCPU / 2 GiB.
# - Language: 60-minute task timeout, 1 vCPU / 512 MiB (API-bound).
# - **max_retries: 0** on all three — ingest retries hours internally
#   (contract § 3.3), dbt runs the full build per invocation, language
#   tracks progress in its cache table. A Cloud Run retry would start a
#   second concurrent run with the same semantics, which is wrong.
#
# **Env vars** that each job will actually need at deploy time
# (project IDs, dataset names, etc.) are set by `--source` deploys.
# Terraform declares the job shape; `--source` fills in what the real
# runtime needs. The `ignore_changes` list covers the env field too so
# deploys don't fight Terraform.

# --- osp-ingest-prod ---

resource "google_cloud_run_v2_job" "osp_ingest_prod" {
  provider = google.prod
  name     = "osp-ingest-prod"
  location = var.region

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = google_service_account.osp_ingest_prod.email
      timeout         = "900s" # 15 min per ADR 0003 § 1
      max_retries     = 0

      containers {
        # Placeholder — superseded by the first --source deploy.
        image = "us-docker.pkg.dev/cloudrun/container/job:latest"

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }
      }
    }
  }

  labels = {
    component = "ingest"
  }

  lifecycle {
    ignore_changes = [
      # Managed by `gcloud run jobs deploy --source` after first deploy.
      client,
      client_version,
      template[0].template[0].containers[0].image,
      template[0].template[0].containers[0].env,
    ]
  }
}

# --- osp-dbt-prod ---

resource "google_cloud_run_v2_job" "osp_dbt_prod" {
  provider = google.prod
  name     = "osp-dbt-prod"
  location = var.region

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = google_service_account.osp_dbt_prod.email
      timeout         = "3600s" # 60 min per ADR 0003 § 1
      max_retries     = 0

      containers {
        image = "us-docker.pkg.dev/cloudrun/container/job:latest"

        resources {
          limits = {
            cpu    = "1"
            memory = "2Gi"
          }
        }
      }
    }
  }

  labels = {
    component = "dbt"
  }

  lifecycle {
    ignore_changes = [
      client,
      client_version,
      template[0].template[0].containers[0].image,
      template[0].template[0].containers[0].env,
    ]
  }
}

# --- osp-language-prod (ADR 0006) ---

resource "google_cloud_run_v2_job" "osp_language_prod" {
  provider = google.prod
  name     = "osp-language-prod"
  location = var.region

  template {
    task_count  = 1
    parallelism = 1

    template {
      service_account = google_service_account.osp_language_prod.email
      timeout         = "3600s" # 60 min per ADR 0006 § 1
      max_retries     = 0

      containers {
        image = "us-docker.pkg.dev/cloudrun/container/job:latest"

        resources {
          limits = {
            cpu    = "1"
            memory = "512Mi"
          }
        }
      }
    }
  }

  labels = {
    component = "language"
  }

  lifecycle {
    ignore_changes = [
      client,
      client_version,
      template[0].template[0].containers[0].image,
      template[0].template[0].containers[0].env,
    ]
  }
}
