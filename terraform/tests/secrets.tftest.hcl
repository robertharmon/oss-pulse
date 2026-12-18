# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (DECISIONS § 2 single region, § 5 secrets as empty shells,
# § 11 scope boundaries; secrets.tf header) — not reality. A failing
# assert here means the module's secret-shell config drifted from the
# spec, not that the cloud did.
#
# Every run block uses `command = plan`: all invariants below read
# user-set attributes on `google_secret_manager_secret` resources
# (secret_id literals, replication location, labels), none of which
# cross a resource dependency edge. No `mock_resource` block is needed.

# --- Inputs ---------------------------------------------------------------
# Placeholder strings only. Real project IDs never land in tests.

variables {
  dev_project_id     = "oss-pulse-dev-test"
  prod_project_id    = "oss-pulse-prod-test"
  region             = "us-central1"
  author_email       = "test@example.invalid"
  billing_account_id = "000000-000000-000000"
}

# --- Mocks ----------------------------------------------------------------
# Mock both aliased providers. `mock_data` on `google_project` pins the
# `.number` the module's `locals.prod_project_number` reads, so plan
# resolves without hitting the Cloud Resource Manager API.

mock_provider "google" {
  alias = "dev"

  mock_data "google_project" {
    defaults = {
      number     = "111111111111"
      project_id = "oss-pulse-dev-test"
    }
  }
}

mock_provider "google" {
  alias = "prod"

  mock_data "google_project" {
    defaults = {
      number     = "222222222222"
      project_id = "oss-pulse-prod-test"
    }
  }
}

# --- Invariant 1: secret_id literals match the locked names ---------------
# Downstream consumers reference these secrets by name — IAM bindings
# that grant `secretmanager.secretAccessor`, Cloud Run jobs'
# `--set-secrets` wiring, and the author's manual `gcloud secrets
# versions add` commands in the RUNBOOK. Drift here breaks every
# downstream lookup silently. Source: secrets.tf header bullets.

run "secret_ids_match_locked_names" {
  command = plan

  assert {
    condition     = google_secret_manager_secret.discord_webhook_url.secret_id == "osp_discord_webhook_url"
    error_message = "discord_webhook_url.secret_id must be \"osp_discord_webhook_url\" — secrets.tf header + ADR 0007."
  }

  assert {
    condition     = google_secret_manager_secret.github_token.secret_id == "osp_github_token"
    error_message = "github_token.secret_id must be \"osp_github_token\" — secrets.tf header + ADR 0006 § 1."
  }
}

# --- Invariant 2: user-managed, single-region replication -----------------
# The real spec protection here: Google's `automatic` replication writes
# to multiple regions, which would silently violate DECISIONS § 2
# (single region) and § 11 (scope boundaries). If someone switched these
# from `user_managed` to `automatic`, Terraform would happily apply and
# the breach would only surface in a billing-export review. The
# `replication`, `user_managed`, and `replicas` blocks are each
# set-shaped single-element blocks under the google v6 schema; `one()`
# unwraps each level (and errors if more than one is ever added, which
# would itself be spec drift worth catching). Source: secrets.tf header
# ("Replication is user-managed, pinned to `var.region`") + DECISIONS
# § 2.

run "secrets_pinned_to_us_central1_user_managed" {
  command = plan

  assert {
    condition = (
      one(one(one(google_secret_manager_secret.discord_webhook_url.replication).user_managed).replicas).location
      == "us-central1"
    )
    error_message = "discord_webhook_url replica location must be \"us-central1\" (user_managed) — DECISIONS § 2 + § 11."
  }

  assert {
    condition = (
      one(one(one(google_secret_manager_secret.github_token.replication).user_managed).replicas).location
      == "us-central1"
    )
    error_message = "github_token replica location must be \"us-central1\" (user_managed) — DECISIONS § 2 + § 11."
  }
}

# --- Invariant 3: component labels --------------------------------------
# cost_model § 10 — the `component` label is the cost attribution key
# for billing-export breakdowns. The Discord webhook rolls up under
# `ops` (alerting plumbing); the GitHub token rolls up under
# `language` (the only runtime that reads it, per secrets.tf header +
# ADR 0006 § 1). `app`, `env` and `managed_by` flow in from the
# provider default_labels (providers.tf) and aren't asserted here.

run "secrets_have_expected_component_labels" {
  command = plan

  assert {
    condition     = google_secret_manager_secret.discord_webhook_url.labels["component"] == "ops"
    error_message = "discord_webhook_url.labels[\"component\"] must be \"ops\" — cost_model § 10 + secrets.tf."
  }

  assert {
    condition     = google_secret_manager_secret.github_token.labels["component"] == "language"
    error_message = "github_token.labels[\"component\"] must be \"language\" — cost_model § 10 + secrets.tf."
  }
}
