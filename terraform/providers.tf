# Provider configuration. One `google` provider per project (dev, prod)
# using aliases — the same module manages both projects so the access
# matrix § 4.1 (dev) and § 4.2 (prod) land together.
#
# Credentials are NOT set here:
# - CI reaches dev via Workload Identity Federation (access matrix § 2,
#   `GCP_DEV_CI_SA` + `GCP_DEV_WIF_PROVIDER`), not a key file.
# - The author's Cloud Shell session uses Application Default Credentials
#   under his own login (ADR 0004: no GCP credential on the agent
#   machine).
# - `terraform validate` in CI runs with `-backend=false` and never
#   contacts the API, so providers configured here with no credentials
#   are fine during validation.
#
# Default labels go on every resource that supports them (cost_model
# § 10). Resources can extend them per-resource, not replace them.

provider "google" {
  alias   = "prod"
  project = var.prod_project_id
  region  = var.region

  default_labels = {
    app        = "oss-pulse"
    env        = "prod"
    managed_by = "terraform"
  }
}

provider "google" {
  alias   = "dev"
  project = var.dev_project_id
  region  = var.region

  default_labels = {
    app        = "oss-pulse"
    env        = "dev"
    managed_by = "terraform"
  }
}
