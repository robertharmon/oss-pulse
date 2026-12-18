# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (access matrix § 2 principal table) — not reality. A
# failing assert here means the module's service-account config drifted
# from the spec, not that the cloud did.
#
# The ONLY spec surface asserted here is the `account_id` on each of the
# 13 `google_service_account` resources. `display_name` and `description`
# are cosmetic (not asserted); `google_service_account` doesn't support
# labels, so cost_model § 10's labels story doesn't reach these.
#
# Why `account_id` matters: iam.tf, cloud_run_jobs.tf, scheduler.tf and
# others reference these SAs. `account_id` becomes part of the SA's email
# (`<account_id>@<project_id>.iam.gserviceaccount.com`), and downstream
# consumers hardcode the resulting email in many places not visible from
# Terraform state. A typo'd `account_id` cascades silently through every
# downstream grant and invocation.
#
# Every run block uses `command = plan`: `account_id` is a user-set
# attribute that doesn't cross a resource dependency edge, so no
# `mock_resource` block is needed.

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

# --- Invariant 1: dev service-account IDs match the principal table -------
# Three dev identities per access matrix § 2: the dev Cloud Run jobs'
# runtime SA, the CI-via-WIF SA, and the dev kill-switch SA.

run "dev_service_account_ids_match_principal_table" {
  command = plan

  assert {
    condition     = google_service_account.osp_builder_dev.account_id == "osp-builder-dev"
    error_message = "osp_builder_dev.account_id must be \"osp-builder-dev\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_ci_dev.account_id == "osp-ci-dev"
    error_message = "osp_ci_dev.account_id must be \"osp-ci-dev\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_killswitch_dev.account_id == "osp-killswitch-dev"
    error_message = "osp_killswitch_dev.account_id must be \"osp-killswitch-dev\" — access matrix § 2."
  }
}

# --- Invariant 2: prod service-account IDs match the principal table ------
# Ten prod identities per access matrix § 2: the three runtime job SAs
# (ingest, dbt, language), the scheduler invoker, the dashboard reader,
# the Cloud Build + deploy SAs, the plan/apply pair, the kill switch and
# the Discord alert router.

run "prod_service_account_ids_match_principal_table" {
  command = plan

  assert {
    condition     = google_service_account.osp_ingest_prod.account_id == "osp-ingest-prod"
    error_message = "osp_ingest_prod.account_id must be \"osp-ingest-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_dbt_prod.account_id == "osp-dbt-prod"
    error_message = "osp_dbt_prod.account_id must be \"osp-dbt-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_language_prod.account_id == "osp-language-prod"
    error_message = "osp_language_prod.account_id must be \"osp-language-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_scheduler_prod.account_id == "osp-scheduler-prod"
    error_message = "osp_scheduler_prod.account_id must be \"osp-scheduler-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_dashboard_prod.account_id == "osp-dashboard-prod"
    error_message = "osp_dashboard_prod.account_id must be \"osp-dashboard-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_build_prod.account_id == "osp-build-prod"
    error_message = "osp_build_prod.account_id must be \"osp-build-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_deploy_prod.account_id == "osp-deploy-prod"
    error_message = "osp_deploy_prod.account_id must be \"osp-deploy-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_tf_plan_prod.account_id == "osp-tf-plan-prod"
    error_message = "osp_tf_plan_prod.account_id must be \"osp-tf-plan-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_tf_apply_prod.account_id == "osp-tf-apply-prod"
    error_message = "osp_tf_apply_prod.account_id must be \"osp-tf-apply-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_killswitch_prod.account_id == "osp-killswitch-prod"
    error_message = "osp_killswitch_prod.account_id must be \"osp-killswitch-prod\" — access matrix § 2."
  }

  assert {
    condition     = google_service_account.osp_alert_router_prod.account_id == "osp-alert-router-prod"
    error_message = "osp_alert_router_prod.account_id must be \"osp-alert-router-prod\" — access matrix § 2."
  }
}
