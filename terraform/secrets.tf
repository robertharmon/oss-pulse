# Secret Manager entries. **Empty shells only** — Terraform creates the
# secret resource; the author adds version values by hand in Cloud Shell
# (DECISIONS § 5, architecture § 2 "Infra" bullet: "secrets exist in
# Terraform as empty shells, and values are added by hand").
#
# Two prod secrets exist in v1:
# - `osp_discord_webhook_url` ([ADR 0007](../docs/adr/0007-discord-alerts.md))
#   — the record copy of the Discord channel's webhook URL. The
#   Monitoring notification channel feeds a Pub/Sub topic that the M7
#   `osp-alert-router-prod` Cloud Run function reads; the function
#   reshapes Google's alert JSON into Discord's `{"content": "..."}` and
#   posts to the webhook. How the function reads this secret (a
#   `secretAccessor` grant on the router SA or a deploy-time env var) is
#   a decision for the M7 code PR; access matrix § 4.2 "Not granted, on
#   purpose" currently reflects "no identity reads it programmatically
#   — yet." The GitHub Actions `ci-alerts` environment keeps its own
#   copy as `DISCORD_WEBHOOK_URL`.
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

resource "google_secret_manager_secret" "discord_webhook_url" {
  provider  = google.prod
  secret_id = "osp_discord_webhook_url"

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

# Rename record. The Slack-named resource was introduced in PR #93 and
# superseded by [ADR 0007](../docs/adr/0007-discord-alerts.md) the same
# day; nothing was ever applied, so the move is cosmetic. The `moved`
# block documents the rename for Terraform's benefit in case the state
# bucket ever holds a snapshot that still carries the old address.
moved {
  from = google_secret_manager_secret.slack_webhook_url
  to   = google_secret_manager_secret.discord_webhook_url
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
