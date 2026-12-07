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
# `gcf-artifacts` is the companion repo `gcloud functions deploy`
# auto-creates for Cloud Functions 2nd-gen images. It's declared here
# so Terraform owns the cleanup policy up front, same reason as
# `cloud-run-source-deploy`. Dev's `gcf-artifacts` already exists
# (Session 09's `./deploy.sh deploy ... dev simulate`); `terraform
# apply -target=google_artifact_registry_repository.gcf_artifacts_dev`
# needs a `terraform import` first, or an `import {}` block, which
# Robert handles at the session's apply time rather than persisting
# in config.
#
# Cleanup policy pattern per Google's docs: one KEEP rule names the
# most-recent versions to keep; one DELETE rule covers everything
# else. KEEP wins where they overlap, so the KEEP's 2 newest stay.

locals {
  # Repo ID matches `gcloud` default so `--source` finds and uses it
  # instead of creating a fresh one. Changing this would silently
  # create a second repo.
  source_deploy_repo_id = "cloud-run-source-deploy"

  # Matching `gcloud functions deploy`'s default for Cloud Functions
  # 2nd gen. Same reasoning: if this diverges, gcloud creates a
  # second repo.
  gcf_artifacts_repo_id = "gcf-artifacts"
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

# --- gcf-artifacts (for the kill-switch Cloud Functions gen2 images) ---

resource "google_artifact_registry_repository" "gcf_artifacts_prod" {
  provider      = google.prod
  location      = var.region
  repository_id = local.gcf_artifacts_repo_id
  format        = "DOCKER"
  description   = "Images built by `gcloud functions deploy` for the prod kill-switch function (C5 part 6b)."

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
    component = "killswitch"
  }
}

resource "google_artifact_registry_repository" "gcf_artifacts_dev" {
  provider      = google.dev
  location      = var.region
  repository_id = local.gcf_artifacts_repo_id
  format        = "DOCKER"
  description   = "Images built by `gcloud functions deploy` for the dev kill-switch function. Already exists in dev (Session 09); needs `terraform import` on first apply."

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
    component = "killswitch"
  }
}
