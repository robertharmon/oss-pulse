# Inputs that differ between dev and prod or between months. Everything
# else (bucket names, dataset names, SA emails, etc.) is derived from
# these per DECISIONS § 4 naming conventions, inside the resource
# modules that land in follow-up PRs.
#
# `author_email` is used by access-matrix bindings that grant
# `roles/owner` on each project to the author (access matrix § 4.1,
# § 4.2). No default — forcing the author to pass it keeps a human
# email out of the committed configuration.
#
# Project IDs have no defaults either. The project ID carries the
# creation year (DECISIONS § 1, "locked at project creation, cannot
# change"), and baking it in here would couple the Terraform to a
# specific cutover year.

variable "dev_project_id" {
  type        = string
  description = "GCP project ID for dev, e.g. `oss-pulse-dev-2026`."
}

variable "prod_project_id" {
  type        = string
  description = "GCP project ID for prod, e.g. `oss-pulse-2026`."
}

variable "region" {
  type        = string
  description = "GCP region for every regional resource (DECISIONS § 2)."
  default     = "us-central1"

  validation {
    # Single-region by design — multi-region is an ADR-level change
    # (DECISIONS § 11 scope boundaries).
    condition     = var.region == "us-central1"
    error_message = "Only us-central1 is supported; see DECISIONS § 2 and § 11."
  }
}

variable "author_email" {
  type        = string
  description = "Email of the human author (access matrix § 4.1, § 4.2 owner grant). Passed in; not committed."
}

variable "billing_account_id" {
  type        = string
  description = "Billing account ID the kill-switch SAs need `billing.viewer` on (access matrix § 4.1, § 4.2). Passed in; not committed."
}

variable "github_repo_id" {
  type        = string
  description = "GitHub repository's immutable numeric ID, used by the WIF provider's `assertion.repository_id` condition (access matrix § 2). Fixed at `1406578436` for this repo; typed as string because GitHub returns it as a string in the OIDC claim."
  default     = "1406578436"

  validation {
    condition     = var.github_repo_id == "1406578436"
    error_message = "github_repo_id is the repository's numeric ID (1406578436); do not change without updating access matrix § 2."
  }
}

variable "terraform_state_bucket_name" {
  type        = string
  description = "Name of the Terraform state bucket. External: created by hand (DECISIONS § 1, access matrix § 3 — 'the one bucket Terraform doesn't manage'). Terraform binds IAM on it but does not own it; a `data` source would also work, but a bare name is enough for `google_storage_bucket_iam_member`."
  default     = "osp-terraform-state"
}

variable "wif_pool_id" {
  type        = string
  description = "Workload Identity Pool ID (per project). Access matrix § 2 names this as `<pool>` in the principal-set paths; one value for both dev and prod pools. Default matches Session 09's dev pool, which was created before this Terraform landed (ADR 0008 §Implementation plan step 5, import)."
  default     = "github"
}

variable "wif_provider_id" {
  type        = string
  description = "Workload Identity Pool Provider ID (per pool). Distinct from the pool ID so the OIDC provider can be re-created without destroying the pool. Default matches Session 09's dev provider, which was created before this Terraform landed (ADR 0008 §Implementation plan step 5, import)."
  default     = "github-oidc"
}
