# Workload Identity Federation. One pool + one provider per project
# (dev, prod) matching access matrix § 2:
# - Both trust GitHub's OIDC issuer.
# - Attribute condition rejects tokens whose repository_id isn't this
#   repo's immutable numeric ID, and bans `pull_request_target`
#   (access matrix § 6, security § 6).
# - Attribute mapping exposes `attribute.repository_id` and
#   `attribute.gh_env` so principal-set paths can filter on either.
#
# No key files anywhere — every GCP access from GitHub Actions goes
# through this federation (DECISIONS § 5, access matrix § 6).

locals {
  # GitHub's OIDC issuer URI. Stable across GitHub's own identity
  # rotations.
  github_oidc_issuer_uri = "https://token.actions.githubusercontent.com"

  # Attribute condition: both projects' providers enforce the same
  # repo-ID + no-pull_request_target rule. Writing it once as a local
  # keeps dev and prod in lock-step; a drift here would mean a dev
  # token could be issued to a different repo's workflow.
  wif_attribute_condition = "assertion.repository_id == '${var.github_repo_id}' && assertion.event_name != 'pull_request_target'"

  # Attribute mapping: both subject (required) and the two attributes
  # principal-set paths reference. GitHub only sends `environment`
  # when a workflow names one, so jobs without an environment can
  # never match a `gh_env` principal set.
  wif_attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
    "attribute.gh_env"        = "assertion.environment"
  }
}

# --- Dev -----------------------------------------------------------------

resource "google_iam_workload_identity_pool" "dev" {
  provider                  = google.dev
  workload_identity_pool_id = var.wif_pool_id
  display_name              = "oss-pulse GitHub (dev)"
  description               = "Federates GitHub Actions tokens to osp-ci-dev for PR checks (access matrix § 2)."
}

resource "google_iam_workload_identity_pool_provider" "dev_github" {
  provider                           = google.dev
  workload_identity_pool_id          = google_iam_workload_identity_pool.dev.workload_identity_pool_id
  workload_identity_pool_provider_id = var.wif_provider_id
  display_name                       = "GitHub Actions (dev)"
  description                        = "OIDC provider for GitHub Actions; attribute condition pins the repo and bans pull_request_target."

  attribute_condition = local.wif_attribute_condition
  attribute_mapping   = local.wif_attribute_mapping

  oidc {
    issuer_uri = local.github_oidc_issuer_uri
  }
}

# --- Prod ----------------------------------------------------------------

resource "google_iam_workload_identity_pool" "prod" {
  provider                  = google.prod
  workload_identity_pool_id = var.wif_pool_id
  display_name              = "oss-pulse GitHub (prod)"
  description               = "Federates GitHub Actions tokens to the prod-plan / prod-apply / prod-deploy identities, each gated by its GitHub Environment (access matrix § 2)."
}

resource "google_iam_workload_identity_pool_provider" "prod_github" {
  provider                           = google.prod
  workload_identity_pool_id          = google_iam_workload_identity_pool.prod.workload_identity_pool_id
  workload_identity_pool_provider_id = var.wif_provider_id
  display_name                       = "GitHub Actions (prod)"
  description                        = "OIDC provider for GitHub Actions; same attribute condition as dev, different pool so principal-set paths can distinguish."

  attribute_condition = local.wif_attribute_condition
  attribute_mapping   = local.wif_attribute_mapping

  oidc {
    issuer_uri = local.github_oidc_issuer_uri
  }
}
