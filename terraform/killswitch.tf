# Kill-switch wiring: Pub/Sub topic that the budget publishes to +
# the two deferred run.invoker IAM rows.
#
# **What Terraform owns:** the Pub/Sub topic that the budget notifies
# into, and every IAM binding around the kill-switch function. Those
# are already in `iam.tf` (project-level + billing-account roles on
# each `osp-killswitch-<env>` SA, PR #96); this file adds the two
# remaining rows (each SA's `run.invoker` on its own Cloud Run service)
# and the Pub/Sub topic itself.
#
# **What Terraform does NOT own:** the `google_cloudfunctions2_function`
# resource itself. Rationale:
# - `gcloud functions deploy --gen2` builds + uploads a source archive
#   and reshapes `build_config` on every invocation. Terraform's
#   `build_config.source.storage_source` would need placeholder values
#   that drift the first time `deploy.sh` runs, even with
#   `ignore_changes`.
# - For dev, the function already exists (Session 09's `./deploy.sh
#   deploy ... dev simulate`) and dev Terraform state is local +
#   gitignored. Adopting it would need an `import {}` block that
#   persists in config forever to cover a one-time state migration.
# - For prod, the function doesn't exist until cutover, and prod's
#   first `terraform apply` + `gcloud functions deploy` happen in the
#   same cutover session anyway.
#
# `killswitch/deploy.sh` keeps managing the function source in both
# envs. This PR trims the script to delegate IAM to Terraform.
#
# The Cloud Monitoring **budget** itself (which publishes to the
# Pub/Sub topic on threshold crossings) is also author-managed in the
# Cloud Console per `docs/author_setup.md` §2.1. `google_billing_budget`
# exists, but setting it up programmatically needs billing-account-level
# IAM that no agent-adjacent identity holds. Leaving it hand-managed
# matches the DECISIONS § 1 "created by hand" posture for the surface
# that touches money.

locals {
  # Pub/Sub topic name per `killswitch/deploy.sh`'s `$topic`: same
  # pattern as the SA name but with `-budget-` instead of `-killswitch-`.
  budget_topic_id_dev  = "osp-budget-dev"
  budget_topic_id_prod = "osp-budget-prod"

  # Kill-switch Cloud Run service names, used by the `run.invoker` IAM
  # rows below. These string-match the function's auto-created
  # `google_cloud_run_v2_service` since Cloud Functions gen2 deploys as
  # Cloud Run under the hood.
  killswitch_service_name_dev  = "osp-killswitch-dev"
  killswitch_service_name_prod = "osp-killswitch-prod"
}

# --- Pub/Sub topics ---

resource "google_pubsub_topic" "budget_dev" {
  provider = google.dev
  name     = local.budget_topic_id_dev

  labels = {
    component = "killswitch"
  }
}

resource "google_pubsub_topic" "budget_prod" {
  provider = google.prod
  name     = local.budget_topic_id_prod

  labels = {
    component = "killswitch"
  }
}

# --- Deferred run.invoker IAM rows (access matrix § 4.1 / § 4.2) ---
#
# Each killswitch SA invokes its own Cloud Run service — the function's
# Eventarc trigger runs as the SA and must be allowed to call the
# function. These rows are the two the IAM PR (#96) deferred because
# the Cloud Run services they reference are created by `deploy.sh`,
# not by Terraform. `google_cloud_run_service_iam_member` accepts the
# service name as a plain string, so the binding can land without the
# service being Terraform-managed.

resource "google_cloud_run_service_iam_member" "killswitch_dev_self_invoker" {
  provider = google.dev
  location = var.region
  service  = local.killswitch_service_name_dev
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.osp_killswitch_dev.email}"
}

resource "google_cloud_run_service_iam_member" "killswitch_prod_self_invoker" {
  provider = google.prod
  location = var.region
  service  = local.killswitch_service_name_prod
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.osp_killswitch_prod.email}"
}
