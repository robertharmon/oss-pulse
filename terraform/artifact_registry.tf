# Artifact Registry repositories. Two `cloud-run-source-deploy`
# repos — one per project — hold the images that `gcloud run jobs
# deploy --source` builds via Cloud Build (DECISIONS § 10).
#
# `gcloud` would auto-create these repos on first `--source` deploy
# **without** a cleanup policy, so Terraform declares them up front
# with the keep-2-newest policy baked in. cost_model § 6 names this
# policy and estimates $0.02–0.20/month overage even with it in place;
# without it, image storage grows unbounded.
#
# **Not in this PR:** `gcf-artifacts` — auto-created by
# `gcloud functions deploy` for the kill-switch function. Lands with
# C5 part 6b (the kill-switch Terraform migration); the existing
# dev `gcf-artifacts` repo (created by `killswitch/deploy.sh` in
# Session 09) will be imported into state then.
#
# Cleanup policy pattern per Google's docs: one KEEP rule names the
# most-recent versions to keep; one DELETE rule covers everything
# else. KEEP wins where they overlap, so the KEEP's 2 newest stay.

locals {
  # Repo ID matches `gcloud` default so `--source` finds and uses it
  # instead of creating a fresh one. Changing this would silently
  # create a second repo.
  source_deploy_repo_id = "cloud-run-source-deploy"
}

# --- Prod ---

resource "google_artifact_registry_repository" "source_deploy_prod" {
  provider      = google.prod
  location      = var.region
  repository_id = local.source_deploy_repo_id
  format        = "DOCKER"
  description   = "Images built by `gcloud run jobs deploy --source` (DECISIONS § 10, cost_model § 6)."

  cleanup_policies {
    id     = "keep-2-newest"
    action = "KEEP"

    most_recent_versions {
      keep_count = 2
    }
  }

  cleanup_policies {
    id     = "delete-older-than-newest-2"
    action = "DELETE"

    condition {
      tag_state = "ANY"
    }
  }

  cleanup_policy_dry_run = false

  labels = {
    component = "deploy"
  }
}

# --- Dev ---

resource "google_artifact_registry_repository" "source_deploy_dev" {
  provider      = google.dev
  location      = var.region
  repository_id = local.source_deploy_repo_id
  format        = "DOCKER"
  description   = "Images built by `gcloud run jobs deploy --source` against the dev Cloud Run jobs during M3+ test runs."

  cleanup_policies {
    id     = "keep-2-newest"
    action = "KEEP"

    most_recent_versions {
      keep_count = 2
    }
  }

  cleanup_policies {
    id     = "delete-older-than-newest-2"
    action = "DELETE"

    condition {
      tag_state = "ANY"
    }
  }

  cleanup_policy_dry_run = false

  labels = {
    component = "deploy"
  }
}
