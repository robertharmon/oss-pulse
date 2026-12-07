# Secret Manager entries. **Empty shells only** — Terraform creates the
# secret resource; the author adds version values by hand in Cloud Shell
# (DECISIONS § 5, architecture § 2 "Infra" bullet: "secrets exist in
# Terraform as empty shells, and values are added by hand").
#
# Two prod secrets exist in v1:
# - `osp_slack_webhook_url` — the record copy of the Cloud Monitoring
#   notification channel's webhook URL. **No identity reads it
#   programmatically** (access matrix § 4.2 "Not granted, on purpose"):
#   the Monitoring notification channel is created by hand with the
#   value, and the GitHub Actions `ci-alerts` environment keeps its own
#   copy. This resource exists only as the project's authoritative
#   record of what the current webhook is (RUNBOOK § 3.4).
# - `osp_github_token` — read by `osp-language-prod` to authenticate
#   the weekly REST API lookup (ADR 0006 § 1, security § 3.2). The
#   `secretmanager.secretAccessor` grant lands in the IAM-bindings PR,
#   not here.
#
# No `google_secret_manager_secret_version` resources: Terraform never
# holds secret values (DECISIONS § 5). The author adds and rotates
# versions by hand per the RUNBOOK § 3.4 procedure.
#
# Replication is user-managed, pinned to `var.region` (us-central1 per
# DECISIONS § 2). Google's "automatic" replication writes to multiple
# regions, which would violate DECISIONS § 2 and § 11.

resource "google_secret_manager_secret" "slack_webhook_url" {
  provider  = google.prod
  secret_id = "osp_slack_webhook_url"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  labels = {
    component = "ops"
  }
}

resource "google_secret_manager_secret" "github_token" {
  provider  = google.prod
  secret_id = "osp_github_token"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  labels = {
    component = "language"
  }
}
