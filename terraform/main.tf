# The module's entry point. Real resources (buckets, datasets, service
# accounts, grants, Cloud Run jobs, Scheduler jobs, alert policy,
# Artifact Registry repo) land in follow-up PRs under M5, one subject at
# a time, each matching the access matrix § 4 rows and the architecture
# § 2 "Infra" list.
#
# This file stays here, empty, so `terraform init` and `terraform
# validate` have a canonical entry point once providers are configured.
# A `data "google_project"` on each project also forces Terraform to
# bind the provider aliases to real projects at plan time instead of
# failing on the first real resource.

# `data` instead of `resource` — Terraform doesn't manage the projects
# themselves (DECISIONS § 1: created by hand by the author; access matrix
# § 1 "least privilege"). Reading each project confirms the provider
# alias wired up and the project ID is valid.

data "google_project" "dev" {
  provider   = google.dev
  project_id = var.dev_project_id
}

# Prod lookup is gated behind the sentinel `oss-pulse-prod-tbd`. Before
# cutover the prod project doesn't exist, so the data source would fail
# on every plan/import (ADR 0008 §Cutover migration). The sentinel lets
# dev-only work proceed with the same module; at cutover the author
# sets `prod_project_id` to the real value and the data source wakes
# up. Every downstream reference to the prod project number goes
# through `local.prod_project_number` (below), not the data source
# directly, so references don't need their own conditional.
data "google_project" "prod" {
  provider   = google.prod
  project_id = var.prod_project_id
  count      = var.prod_project_id == "oss-pulse-prod-tbd" ? 0 : 1
}

locals {
  # The prod project number is a placeholder string until the real prod
  # project exists. Downstream references resolve to this; no prod-
  # aliased resource should be `terraform apply`'d while the placeholder
  # is in play (which is enforced by the dev-only build-out posture, not
  # by Terraform). Once cutover sets `prod_project_id`, this flips to
  # the real number on the next plan.
  prod_project_number = length(data.google_project.prod) > 0 ? data.google_project.prod[0].number : "PROD-PROJECT-TBD"
}
