# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (access matrix § 4.1 dev, § 4.2 prod, ADR 0006 language,
# ADR 0007 alerting) — not reality. A failing assert here means the
# module's IAM config drifted from the spec, not that the cloud did.
#
# Every run block uses `command = plan`. Every assert below reads
# user-set attributes (`role`, `project`, `bucket`, `dataset_id`,
# `secret_id`, `topic`, `billing_account_id`) or `member` strings whose
# only interpolations are variables / the mocked `google_project.number`
# / user-set pool IDs. Nothing crosses a `google_service_account.*.email`
# or `.name` dependency edge, so no `mock_resource` is needed.
#
# Deliberately NOT covered in this PR (deferred to a follow-up):
#   - Every `member = "serviceAccount:${google_service_account.osp_<x>.email}"`
#     on `google_project_iam_member` / `google_bigquery_dataset_iam_member` /
#     `google_storage_bucket_iam_member` / `google_secret_manager_secret_iam_member`
#     / `google_billing_account_iam_member`. The `.email` reference crosses a
#     resource dependency edge and plan leaves it unknown; distinguishing
#     SA A from SA B needs `command = apply` + per-run `override_resource`.
#   - `service_account_id` on `google_service_account_iam_member` for the
#     same reason (`.name` reference).
#   - The five `deploy_prod_act_as_*` serviceAccountUser bindings
#     (both `service_account_id` AND `member` cross dep-edges).
#   - `deploy_prod_act_as_alert_router` (same shape).

# --- Inputs ---------------------------------------------------------------
# Placeholder strings only. Real project IDs and real author emails
# never land in tests.

variables {
  dev_project_id     = "oss-pulse-dev-test"
  prod_project_id    = "oss-pulse-prod-test"
  region             = "us-central1"
  author_email       = "test@example.invalid"
  billing_account_id = "000000-000000-000000"
}

# --- Mocks ----------------------------------------------------------------
# Mock both aliased providers. `mock_data` on `google_project` pins the
# `.number` the module reads via `data.google_project.dev.number` (dev
# WIF member) and `local.prod_project_number` (prod WIF members, prod
# monitoring service agent), so plan resolves without hitting the Cloud
# Resource Manager API. No `mock_resource "google_service_account"`
# needed — see the file header's "Deliberately NOT covered" list.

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

# ========================================================================
# Dev — access matrix § 4.1
# ========================================================================

# --- Invariant 1: author owner on dev -------------------------------------
# Access matrix § 4.1 — the author gets `roles/owner` on the dev project.
# `member` resolves at plan: `"user:${var.author_email}"` interpolates
# only the variable (set above to `"test@example.invalid"`).

run "author_owner_dev_matches_spec" {
  command = plan

  assert {
    condition     = google_project_iam_member.author_owner_dev.role == "roles/owner"
    error_message = "author_owner_dev.role must be \"roles/owner\" — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.author_owner_dev.project == var.dev_project_id
    error_message = "author_owner_dev.project must be var.dev_project_id — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.author_owner_dev.member == "user:test@example.invalid"
    error_message = "author_owner_dev.member must be \"user:${var.author_email}\" — access matrix § 4.1."
  }
}

# --- Invariant 2: osp-builder-dev role-set + raw bucket binding -----------
# Access matrix § 4.1 — the builder SA gets
# {bigquery.dataEditor, bigquery.jobUser} project-wide plus
# storage.objectUser on the dev raw-events bucket. `member` assertions
# skipped — cross SA dep-edge, deferred.

run "builder_dev_roles_and_bucket" {
  command = plan

  # Project-level role set equals exactly the matrix row (no extras,
  # none missing).
  assert {
    condition = toset([
      google_project_iam_member.builder_dev_bigquery_data_editor.role,
      google_project_iam_member.builder_dev_bigquery_job_user.role,
    ]) == toset(["roles/bigquery.dataEditor", "roles/bigquery.jobUser"])
    error_message = "osp-builder-dev project role-set must equal {bigquery.dataEditor, bigquery.jobUser} — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.builder_dev_bigquery_data_editor.project == var.dev_project_id
    error_message = "builder_dev_bigquery_data_editor.project must be var.dev_project_id — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.builder_dev_bigquery_job_user.project == var.dev_project_id
    error_message = "builder_dev_bigquery_job_user.project must be var.dev_project_id — access matrix § 4.1."
  }

  # Bucket binding — `bucket` on the IAM member reads
  # `google_storage_bucket.raw_events_dev.name`, which is user-set to
  # the literal `"osp-raw-events-dev"` in buckets.tf (resolves at plan).
  assert {
    condition     = google_storage_bucket_iam_member.builder_dev_raw_bucket.role == "roles/storage.objectUser"
    error_message = "builder_dev_raw_bucket.role must be \"roles/storage.objectUser\" — access matrix § 4.1."
  }

  assert {
    condition     = google_storage_bucket_iam_member.builder_dev_raw_bucket.bucket == "osp-raw-events-dev"
    error_message = "builder_dev_raw_bucket.bucket must target \"osp-raw-events-dev\" — access matrix § 4.1."
  }
}

# --- Invariant 3: osp-ci-dev role-set + WIF principal-set -----------------
# Access matrix § 4.1 — the CI SA gets
# {bigquery.dataEditor, bigquery.jobUser} project-wide, and is
# federated from any workflow in this repo via
# `attribute.repository_id/<repo_id>` on the dev WIF pool. The WIF
# member string is the security-critical anchor: pool project number
# (mocked to 111111111111), pool id (var default "github"), and the
# repo id (var default "1406578436"). `service_account_id` is skipped —
# cross SA dep-edge, deferred.

run "ci_dev_roles_and_wif" {
  command = plan

  assert {
    condition = toset([
      google_project_iam_member.ci_dev_bigquery_data_editor.role,
      google_project_iam_member.ci_dev_bigquery_job_user.role,
    ]) == toset(["roles/bigquery.dataEditor", "roles/bigquery.jobUser"])
    error_message = "osp-ci-dev project role-set must equal {bigquery.dataEditor, bigquery.jobUser} — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.ci_dev_bigquery_data_editor.project == var.dev_project_id
    error_message = "ci_dev_bigquery_data_editor.project must be var.dev_project_id — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.ci_dev_bigquery_job_user.project == var.dev_project_id
    error_message = "ci_dev_bigquery_job_user.project must be var.dev_project_id — access matrix § 4.1."
  }

  assert {
    condition     = google_service_account_iam_member.ci_dev_wif.role == "roles/iam.workloadIdentityUser"
    error_message = "ci_dev_wif.role must be \"roles/iam.workloadIdentityUser\" — access matrix § 4.1."
  }

  assert {
    condition     = google_service_account_iam_member.ci_dev_wif.member == "principalSet://iam.googleapis.com/projects/111111111111/locations/global/workloadIdentityPools/github/attribute.repository_id/1406578436"
    error_message = "ci_dev_wif.member must be the dev-pool principal-set scoped to attribute.repository_id/1406578436 — access matrix § 4.1, security § 6."
  }
}

# --- Invariant 4: osp-killswitch-dev role-set + billing binding -----------
# Access matrix § 4.1 — the kill-switch SA gets
# {billing.projectManager, browser, serviceusage.serviceUsageConsumer}
# project-wide, and `billing.viewer` on the billing account. `member`
# skipped (cross SA dep-edge).

run "killswitch_dev_roles_and_billing" {
  command = plan

  assert {
    condition = toset([
      google_project_iam_member.killswitch_dev_billing_manager.role,
      google_project_iam_member.killswitch_dev_browser.role,
      google_project_iam_member.killswitch_dev_serviceusage.role,
      ]) == toset([
      "roles/billing.projectManager",
      "roles/browser",
      "roles/serviceusage.serviceUsageConsumer",
    ])
    error_message = "osp-killswitch-dev project role-set must equal {billing.projectManager, browser, serviceusage.serviceUsageConsumer} — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.killswitch_dev_billing_manager.project == var.dev_project_id
    error_message = "killswitch_dev_billing_manager.project must be var.dev_project_id — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.killswitch_dev_browser.project == var.dev_project_id
    error_message = "killswitch_dev_browser.project must be var.dev_project_id — access matrix § 4.1."
  }

  assert {
    condition     = google_project_iam_member.killswitch_dev_serviceusage.project == var.dev_project_id
    error_message = "killswitch_dev_serviceusage.project must be var.dev_project_id — access matrix § 4.1."
  }

  assert {
    condition     = google_billing_account_iam_member.killswitch_dev_billing_viewer.role == "roles/billing.viewer"
    error_message = "killswitch_dev_billing_viewer.role must be \"roles/billing.viewer\" — access matrix § 4.1."
  }

  assert {
    condition     = google_billing_account_iam_member.killswitch_dev_billing_viewer.billing_account_id == var.billing_account_id
    error_message = "killswitch_dev_billing_viewer.billing_account_id must be var.billing_account_id — access matrix § 4.1."
  }
}

# ========================================================================
# Prod — access matrix § 4.2
# ========================================================================

# --- Invariant 5: author owner on prod ------------------------------------
# Access matrix § 4.2 — same owner grant, prod project.

run "author_owner_prod_matches_spec" {
  command = plan

  assert {
    condition     = google_project_iam_member.author_owner_prod.role == "roles/owner"
    error_message = "author_owner_prod.role must be \"roles/owner\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.author_owner_prod.project == var.prod_project_id
    error_message = "author_owner_prod.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.author_owner_prod.member == "user:test@example.invalid"
    error_message = "author_owner_prod.member must be \"user:${var.author_email}\" — access matrix § 4.2."
  }
}

# --- Invariant 6: osp-ingest-prod — bucket + raw dataset + jobUser --------
# Access matrix § 4.2 — the ingest SA writes raw events (bucket +
# raw_prod dataset) and runs BQ load jobs. `member` skipped
# (cross SA dep-edge).

run "ingest_prod_bucket_dataset_and_project" {
  command = plan

  assert {
    condition     = google_storage_bucket_iam_member.ingest_prod_raw_bucket.role == "roles/storage.objectUser"
    error_message = "ingest_prod_raw_bucket.role must be \"roles/storage.objectUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_storage_bucket_iam_member.ingest_prod_raw_bucket.bucket == "osp-raw-events-prod"
    error_message = "ingest_prod_raw_bucket.bucket must target \"osp-raw-events-prod\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.ingest_prod_raw_dataset.role == "roles/bigquery.dataEditor"
    error_message = "ingest_prod_raw_dataset.role must be \"roles/bigquery.dataEditor\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.ingest_prod_raw_dataset.dataset_id == "osp_raw_prod"
    error_message = "ingest_prod_raw_dataset.dataset_id must target \"osp_raw_prod\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.ingest_prod_bigquery_job_user.role == "roles/bigquery.jobUser"
    error_message = "ingest_prod_bigquery_job_user.role must be \"roles/bigquery.jobUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.ingest_prod_bigquery_job_user.project == var.prod_project_id
    error_message = "ingest_prod_bigquery_job_user.project must be var.prod_project_id — access matrix § 4.2."
  }
}

# --- Invariant 7: osp-dbt-prod — three datasets + jobUser -----------------
# Access matrix § 4.2 — dbt reads raw_prod, writes staging_prod and
# analytics_prod, runs BQ jobs. `member` skipped (cross SA dep-edge).

run "dbt_prod_datasets_and_project" {
  command = plan

  assert {
    condition     = google_bigquery_dataset_iam_member.dbt_prod_raw_viewer.role == "roles/bigquery.dataViewer"
    error_message = "dbt_prod_raw_viewer.role must be \"roles/bigquery.dataViewer\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.dbt_prod_raw_viewer.dataset_id == "osp_raw_prod"
    error_message = "dbt_prod_raw_viewer.dataset_id must target \"osp_raw_prod\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.dbt_prod_staging_editor.role == "roles/bigquery.dataEditor"
    error_message = "dbt_prod_staging_editor.role must be \"roles/bigquery.dataEditor\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.dbt_prod_staging_editor.dataset_id == "osp_staging_prod"
    error_message = "dbt_prod_staging_editor.dataset_id must target \"osp_staging_prod\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.dbt_prod_analytics_editor.role == "roles/bigquery.dataEditor"
    error_message = "dbt_prod_analytics_editor.role must be \"roles/bigquery.dataEditor\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.dbt_prod_analytics_editor.dataset_id == "osp_analytics_prod"
    error_message = "dbt_prod_analytics_editor.dataset_id must target \"osp_analytics_prod\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.dbt_prod_bigquery_job_user.role == "roles/bigquery.jobUser"
    error_message = "dbt_prod_bigquery_job_user.role must be \"roles/bigquery.jobUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.dbt_prod_bigquery_job_user.project == var.prod_project_id
    error_message = "dbt_prod_bigquery_job_user.project must be var.prod_project_id — access matrix § 4.2."
  }
}

# --- Invariant 8: osp-language-prod — github_token secret + analytics -----
# ADR 0006 + access matrix § 4.2 — the language SA reads the GitHub
# token secret (secret_id `"osp_github_token"`, per secrets.tf), writes
# analytics_prod, runs BQ jobs. `member` skipped (cross SA dep-edge).

run "language_prod_secret_dataset_and_project" {
  command = plan

  assert {
    condition     = google_secret_manager_secret_iam_member.language_prod_github_token.role == "roles/secretmanager.secretAccessor"
    error_message = "language_prod_github_token.role must be \"roles/secretmanager.secretAccessor\" — access matrix § 4.2, ADR 0006."
  }

  assert {
    condition     = google_secret_manager_secret_iam_member.language_prod_github_token.secret_id == "osp_github_token"
    error_message = "language_prod_github_token.secret_id must target \"osp_github_token\" — ADR 0006, secrets.tf."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.language_prod_analytics_editor.role == "roles/bigquery.dataEditor"
    error_message = "language_prod_analytics_editor.role must be \"roles/bigquery.dataEditor\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.language_prod_analytics_editor.dataset_id == "osp_analytics_prod"
    error_message = "language_prod_analytics_editor.dataset_id must target \"osp_analytics_prod\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.language_prod_bigquery_job_user.role == "roles/bigquery.jobUser"
    error_message = "language_prod_bigquery_job_user.role must be \"roles/bigquery.jobUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.language_prod_bigquery_job_user.project == var.prod_project_id
    error_message = "language_prod_bigquery_job_user.project must be var.prod_project_id — access matrix § 4.2."
  }
}

# --- Invariant 9: osp-dashboard-prod — analytics viewer + jobUser ---------
# Access matrix § 4.2 — dashboard reads analytics_prod, runs BQ jobs.
# `member` skipped (cross SA dep-edge).

run "dashboard_prod_dataset_and_project" {
  command = plan

  assert {
    condition     = google_bigquery_dataset_iam_member.dashboard_prod_analytics_viewer.role == "roles/bigquery.dataViewer"
    error_message = "dashboard_prod_analytics_viewer.role must be \"roles/bigquery.dataViewer\" — access matrix § 4.2."
  }

  assert {
    condition     = google_bigquery_dataset_iam_member.dashboard_prod_analytics_viewer.dataset_id == "osp_analytics_prod"
    error_message = "dashboard_prod_analytics_viewer.dataset_id must target \"osp_analytics_prod\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.dashboard_prod_bigquery_job_user.role == "roles/bigquery.jobUser"
    error_message = "dashboard_prod_bigquery_job_user.role must be \"roles/bigquery.jobUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.dashboard_prod_bigquery_job_user.project == var.prod_project_id
    error_message = "dashboard_prod_bigquery_job_user.project must be var.prod_project_id — access matrix § 4.2."
  }
}

# --- Invariant 10: osp-build-prod — run.builder ---------------------------
# Access matrix § 4.2 — Cloud Build SA gets `run.builder`. `member`
# skipped (cross SA dep-edge).

run "build_prod_matches_spec" {
  command = plan

  assert {
    condition     = google_project_iam_member.build_prod_run_builder.role == "roles/run.builder"
    error_message = "build_prod_run_builder.role must be \"roles/run.builder\" — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.build_prod_run_builder.project == var.prod_project_id
    error_message = "build_prod_run_builder.project must be var.prod_project_id — access matrix § 4.2."
  }
}

# --- Invariant 11: osp-deploy-prod project role-set -----------------------
# Access matrix § 4.2 — deploy SA gets
# {run.sourceDeveloper, serviceusage.serviceUsageConsumer} project-wide.
# The five `deploy_prod_act_as_*` serviceAccountUser bindings are
# skipped — both `service_account_id` AND `member` cross SA dep-edges.

run "deploy_prod_project_role_set" {
  command = plan

  assert {
    condition = toset([
      google_project_iam_member.deploy_prod_run_source_developer.role,
      google_project_iam_member.deploy_prod_serviceusage.role,
    ]) == toset(["roles/run.sourceDeveloper", "roles/serviceusage.serviceUsageConsumer"])
    error_message = "osp-deploy-prod project role-set must equal {run.sourceDeveloper, serviceusage.serviceUsageConsumer} — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.deploy_prod_run_source_developer.project == var.prod_project_id
    error_message = "deploy_prod_run_source_developer.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.deploy_prod_serviceusage.project == var.prod_project_id
    error_message = "deploy_prod_serviceusage.project must be var.prod_project_id — access matrix § 4.2."
  }
}

# --- Invariant 12: osp-tf-plan-prod — role-set + state bucket + WIF -------
# Access matrix § 4.2 — Terraform plan SA gets read-only project roles,
# objectViewer on the state bucket, and is federated from the
# `prod-plan` GitHub environment only. The WIF member is the
# security-critical anchor: pool project number (mocked to 222222222222),
# pool id (var default "github"), and the `prod-plan` env suffix.
# `service_account_id` skipped (cross SA dep-edge).

run "tf_plan_prod_roles_state_bucket_and_wif" {
  command = plan

  assert {
    condition = toset([
      google_project_iam_member.tf_plan_prod_viewer.role,
      google_project_iam_member.tf_plan_prod_security_reviewer.role,
    ]) == toset(["roles/viewer", "roles/iam.securityReviewer"])
    error_message = "osp-tf-plan-prod project role-set must equal {viewer, iam.securityReviewer} — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.tf_plan_prod_viewer.project == var.prod_project_id
    error_message = "tf_plan_prod_viewer.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.tf_plan_prod_security_reviewer.project == var.prod_project_id
    error_message = "tf_plan_prod_security_reviewer.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_storage_bucket_iam_member.tf_plan_prod_state_bucket.role == "roles/storage.objectViewer"
    error_message = "tf_plan_prod_state_bucket.role must be \"roles/storage.objectViewer\" — access matrix § 4.2."
  }

  assert {
    condition     = google_storage_bucket_iam_member.tf_plan_prod_state_bucket.bucket == "osp-terraform-state"
    error_message = "tf_plan_prod_state_bucket.bucket must target \"osp-terraform-state\" — access matrix § 3 / § 4.2, var.terraform_state_bucket_name default."
  }

  assert {
    condition     = google_service_account_iam_member.tf_plan_prod_wif.role == "roles/iam.workloadIdentityUser"
    error_message = "tf_plan_prod_wif.role must be \"roles/iam.workloadIdentityUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_service_account_iam_member.tf_plan_prod_wif.member == "principalSet://iam.googleapis.com/projects/222222222222/locations/global/workloadIdentityPools/github/attribute.gh_env/prod-plan"
    error_message = "tf_plan_prod_wif.member must be the prod-pool principal-set scoped to attribute.gh_env/prod-plan — access matrix § 4.2, security § 6."
  }
}

# --- Invariant 13: osp-tf-apply-prod — role-set + state bucket + WIF ------
# Access matrix § 4.2 — Terraform apply SA gets read-write project
# roles, objectAdmin on the state bucket, federated from the
# `prod-apply` GitHub environment only. `service_account_id` skipped.

run "tf_apply_prod_roles_state_bucket_and_wif" {
  command = plan

  assert {
    condition = toset([
      google_project_iam_member.tf_apply_prod_editor.role,
      google_project_iam_member.tf_apply_prod_security_admin.role,
    ]) == toset(["roles/editor", "roles/iam.securityAdmin"])
    error_message = "osp-tf-apply-prod project role-set must equal {editor, iam.securityAdmin} — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.tf_apply_prod_editor.project == var.prod_project_id
    error_message = "tf_apply_prod_editor.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.tf_apply_prod_security_admin.project == var.prod_project_id
    error_message = "tf_apply_prod_security_admin.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_storage_bucket_iam_member.tf_apply_prod_state_bucket.role == "roles/storage.objectAdmin"
    error_message = "tf_apply_prod_state_bucket.role must be \"roles/storage.objectAdmin\" — access matrix § 4.2."
  }

  assert {
    condition     = google_storage_bucket_iam_member.tf_apply_prod_state_bucket.bucket == "osp-terraform-state"
    error_message = "tf_apply_prod_state_bucket.bucket must target \"osp-terraform-state\" — access matrix § 3 / § 4.2, var.terraform_state_bucket_name default."
  }

  assert {
    condition     = google_service_account_iam_member.tf_apply_prod_wif.role == "roles/iam.workloadIdentityUser"
    error_message = "tf_apply_prod_wif.role must be \"roles/iam.workloadIdentityUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_service_account_iam_member.tf_apply_prod_wif.member == "principalSet://iam.googleapis.com/projects/222222222222/locations/global/workloadIdentityPools/github/attribute.gh_env/prod-apply"
    error_message = "tf_apply_prod_wif.member must be the prod-pool principal-set scoped to attribute.gh_env/prod-apply — access matrix § 4.2, security § 6."
  }
}

# --- Invariant 14: osp-deploy-prod WIF ------------------------------------
# Access matrix § 4.2 — deploy SA is federated from the `prod-deploy`
# GitHub environment only. `service_account_id` skipped.

run "deploy_prod_wif_matches_spec" {
  command = plan

  assert {
    condition     = google_service_account_iam_member.deploy_prod_wif.role == "roles/iam.workloadIdentityUser"
    error_message = "deploy_prod_wif.role must be \"roles/iam.workloadIdentityUser\" — access matrix § 4.2."
  }

  assert {
    condition     = google_service_account_iam_member.deploy_prod_wif.member == "principalSet://iam.googleapis.com/projects/222222222222/locations/global/workloadIdentityPools/github/attribute.gh_env/prod-deploy"
    error_message = "deploy_prod_wif.member must be the prod-pool principal-set scoped to attribute.gh_env/prod-deploy — access matrix § 4.2, security § 6."
  }
}

# --- Invariant 15: osp-killswitch-prod role-set + billing binding ---------
# Access matrix § 4.2 — mirrors the dev kill-switch role-set + billing
# viewer on the billing account. `member` skipped (cross SA dep-edge).

run "killswitch_prod_roles_and_billing" {
  command = plan

  assert {
    condition = toset([
      google_project_iam_member.killswitch_prod_billing_manager.role,
      google_project_iam_member.killswitch_prod_browser.role,
      google_project_iam_member.killswitch_prod_serviceusage.role,
      ]) == toset([
      "roles/billing.projectManager",
      "roles/browser",
      "roles/serviceusage.serviceUsageConsumer",
    ])
    error_message = "osp-killswitch-prod project role-set must equal {billing.projectManager, browser, serviceusage.serviceUsageConsumer} — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.killswitch_prod_billing_manager.project == var.prod_project_id
    error_message = "killswitch_prod_billing_manager.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.killswitch_prod_browser.project == var.prod_project_id
    error_message = "killswitch_prod_browser.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_project_iam_member.killswitch_prod_serviceusage.project == var.prod_project_id
    error_message = "killswitch_prod_serviceusage.project must be var.prod_project_id — access matrix § 4.2."
  }

  assert {
    condition     = google_billing_account_iam_member.killswitch_prod_billing_viewer.role == "roles/billing.viewer"
    error_message = "killswitch_prod_billing_viewer.role must be \"roles/billing.viewer\" — access matrix § 4.2."
  }

  assert {
    condition     = google_billing_account_iam_member.killswitch_prod_billing_viewer.billing_account_id == var.billing_account_id
    error_message = "killswitch_prod_billing_viewer.billing_account_id must be var.billing_account_id — access matrix § 4.2."
  }
}

# --- Invariant 16: monitoring service agent → alerts topic ----------------
# ADR 0007, access matrix § 4.2 — Cloud Monitoring's notification
# service agent posts to the `osp-alerts` Pub/Sub topic. The topic
# name is user-set (literal `"osp-alerts"` in alerting.tf). The
# service-agent member string includes the prod project number
# (mocked to 222222222222) and is plan-resolvable in full.

run "monitoring_publishes_alerts_matches_spec" {
  command = plan

  assert {
    condition     = google_pubsub_topic_iam_member.monitoring_publishes_alerts.role == "roles/pubsub.publisher"
    error_message = "monitoring_publishes_alerts.role must be \"roles/pubsub.publisher\" — ADR 0007, access matrix § 4.2."
  }

  assert {
    condition     = google_pubsub_topic_iam_member.monitoring_publishes_alerts.topic == "osp-alerts"
    error_message = "monitoring_publishes_alerts.topic must target \"osp-alerts\" — ADR 0007, alerting.tf."
  }

  assert {
    condition     = google_pubsub_topic_iam_member.monitoring_publishes_alerts.member == "serviceAccount:service-222222222222@gcp-sa-monitoring-notification.iam.gserviceaccount.com"
    error_message = "monitoring_publishes_alerts.member must be the Cloud Monitoring notification service agent (`service-<prod project number>@gcp-sa-monitoring-notification.iam.gserviceaccount.com`) — ADR 0007."
  }
}
