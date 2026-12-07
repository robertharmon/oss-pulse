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

data "google_project" "prod" {
  provider   = google.prod
  project_id = var.prod_project_id
}
