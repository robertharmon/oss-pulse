# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (ADR 0003, ADR 0006, cost_model § 3 + § 8.1, access matrix
# § 4.2, DECISIONS § 2) — not reality. A failing assert here means the
# module's config drifted from the spec, not that the cloud did.
#
# Most run blocks use `command = plan`. Invariants 5 and 6 use
# `command = apply` because they read values that cross a resource
# dependency edge (scheduler job's `oauth_token.service_account_email`
# depends on `google_service_account.osp_scheduler_prod.email`), which
# stays unknown at plan time even with mocks. A mocked `apply` stays
# offline — `mock_provider` short-circuits every API call — and
# resolves those cross-resource values from the `mock_resource`
# defaults we've pinned.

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

  # Pin a regex-valid `name` on every dev `google_service_account` so
  # IAM bindings that reference `<sa>.name` don't trip the provider's
  # apply-time `service_account_id` regex (format:
  # `projects/<project>/serviceAccounts/<email>`). The auto-mocked
  # 8-char value fails the regex. No dev SA email is asserted in this
  # file, so one universal mock is enough.
  mock_resource "google_service_account" {
    defaults = {
      email = "mock-sa@oss-pulse-dev-test.iam.gserviceaccount.com"
      name  = "projects/oss-pulse-dev-test/serviceAccounts/mock-sa@oss-pulse-dev-test.iam.gserviceaccount.com"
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

  # Pin the Scheduler SA's computed `.email` so Invariants 5 and 6 can
  # compare against a literal — without this, the SA's `.email` stays
  # unknown across the dependency graph and the asserts trip Terraform's
  # "Unknown condition value" at plan/apply time. Also pin `name` to a
  # value that satisfies the google provider's apply-time
  # `service_account_id` regex (`projects/<project>/serviceAccounts/<email>`);
  # otherwise unrelated IAM bindings in iam.tf fail when the auto-mocked
  # 8-char `name` doesn't match. These defaults apply to EVERY
  # `google_service_account` in the prod plan, so every SA reports the
  # same email/name here. Fine for this file — no assert distinguishes
  # between SAs — but future test files that need to tell SAs apart
  # should reach for per-run `override_resource` blocks instead of
  # universal `mock_resource` defaults.
  mock_resource "google_service_account" {
    defaults = {
      email = "osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
      name  = "projects/oss-pulse-prod-test/serviceAccounts/osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
    }
  }
}

# --- Invariant 1: every scheduler job has retry_count = 0 -----------------
# ADR 0003 § 1 — a Scheduler retry would start a second concurrent
# execution. Retries belong at the job's internal retry layer (ingest's
# in-run, dbt's catch-up window, language's weekly re-scan), not here.
# `retry_config` is a set-shaped block under the google v6 schema, so
# `one()` unwraps the single block.

run "scheduler_jobs_have_retry_count_zero" {
  command = plan

  assert {
    condition     = one(google_cloud_scheduler_job.osp_ingest_hourly.retry_config).retry_count == 0
    error_message = "osp_ingest_hourly.retry_config.retry_count must be 0 — ADR 0003 § 1."
  }

  assert {
    condition     = one(google_cloud_scheduler_job.osp_dbt_daily.retry_config).retry_count == 0
    error_message = "osp_dbt_daily.retry_config.retry_count must be 0 — ADR 0003 § 1."
  }

  assert {
    condition     = one(google_cloud_scheduler_job.osp_language_weekly.retry_config).retry_count == 0
    error_message = "osp_language_weekly.retry_config.retry_count must be 0 — ADR 0003 § 1."
  }
}

# --- Invariant 2: every scheduler job is on Etc/UTC -----------------------
# DECISIONS § 2 (single region) + contract § 2 — scheduling is UTC-
# aligned across the whole project so cron semantics stay unambiguous
# and the dashboard's "last hour" math doesn't drift.

run "scheduler_jobs_use_etc_utc_time_zone" {
  command = plan

  assert {
    condition     = google_cloud_scheduler_job.osp_ingest_hourly.time_zone == "Etc/UTC"
    error_message = "osp_ingest_hourly.time_zone must be \"Etc/UTC\" — DECISIONS § 2 + contract § 2."
  }

  assert {
    condition     = google_cloud_scheduler_job.osp_dbt_daily.time_zone == "Etc/UTC"
    error_message = "osp_dbt_daily.time_zone must be \"Etc/UTC\" — DECISIONS § 2 + contract § 2."
  }

  assert {
    condition     = google_cloud_scheduler_job.osp_language_weekly.time_zone == "Etc/UTC"
    error_message = "osp_language_weekly.time_zone must be \"Etc/UTC\" — DECISIONS § 2 + contract § 2."
  }
}

# --- Invariant 3: every scheduler job comes up paused ---------------------
# Cutover runbook (stage 8) — jobs land paused so the author can prove
# the pipeline with a manual run before Scheduler starts firing. The
# `lifecycle { ignore_changes = [paused] }` meta-block that lets the
# author unpause without Terraform fighting back is NOT asserted here:
# meta-blocks don't appear in resource plan state.

run "scheduler_jobs_come_up_paused" {
  command = plan

  assert {
    condition     = google_cloud_scheduler_job.osp_ingest_hourly.paused == true
    error_message = "osp_ingest_hourly.paused must be true — cutover runbook stage 8."
  }

  assert {
    condition     = google_cloud_scheduler_job.osp_dbt_daily.paused == true
    error_message = "osp_dbt_daily.paused must be true — cutover runbook stage 8."
  }

  assert {
    condition     = google_cloud_scheduler_job.osp_language_weekly.paused == true
    error_message = "osp_language_weekly.paused must be true — cutover runbook stage 8."
  }
}

# --- Invariant 4: schedules match the locked cadences ---------------------
# - hourly ingest:  "15 * * * *"   — ADR 0003 § 2, 10 min after GH Archive
#                                    publishes with a 5-min buffer.
# - daily dbt:      "30 1 * * *"   — cost_model § 8.1, 01:30 UTC.
# - weekly language:"0 2 * * 1"    — ADR 0006 § 1, Mondays 02:00 UTC.

run "scheduler_jobs_match_locked_cadences" {
  command = plan

  assert {
    condition     = google_cloud_scheduler_job.osp_ingest_hourly.schedule == "15 * * * *"
    error_message = "osp_ingest_hourly.schedule must be \"15 * * * *\" — ADR 0003 § 2."
  }

  assert {
    condition     = google_cloud_scheduler_job.osp_dbt_daily.schedule == "30 1 * * *"
    error_message = "osp_dbt_daily.schedule must be \"30 1 * * *\" — cost_model § 8.1."
  }

  assert {
    condition     = google_cloud_scheduler_job.osp_language_weekly.schedule == "0 2 * * 1"
    error_message = "osp_language_weekly.schedule must be \"0 2 * * 1\" — ADR 0006 § 1."
  }
}

# --- Invariant 5: OAuth SA is osp-scheduler-prod on every job -------------
# Access matrix § 4.2 — the Scheduler SA (`osp-scheduler-prod`) is the
# only identity allowed to mint OAuth tokens that invoke the run-jobs.
# `http_target` and `oauth_token` are block-shaped (list-of-object,
# single element) under the google v6 schema; `one()` unwraps the
# element. Comparison is against a literal — not the symbolic
# `google_service_account.osp_scheduler_prod.email` reference — because
# the scheduler job's `oauth_token.service_account_email` references
# that SA through the dependency graph and plan-time mocks leave it
# unknown. This run uses `command = apply` so the mocked apply
# propagates the `mock_resource "google_service_account"` default
# through to the scheduler job. Still offline — `mock_provider` fakes
# every API call at apply time too.

run "scheduler_jobs_oauth_as_osp_scheduler_prod" {
  command = apply

  assert {
    condition = (
      one(one(google_cloud_scheduler_job.osp_ingest_hourly.http_target).oauth_token).service_account_email
      == "osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
    )
    error_message = "osp_ingest_hourly OAuth SA must be osp-scheduler-prod — access matrix § 4.2."
  }

  assert {
    condition = (
      one(one(google_cloud_scheduler_job.osp_dbt_daily.http_target).oauth_token).service_account_email
      == "osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
    )
    error_message = "osp_dbt_daily OAuth SA must be osp-scheduler-prod — access matrix § 4.2."
  }

  assert {
    condition = (
      one(one(google_cloud_scheduler_job.osp_language_weekly.http_target).oauth_token).service_account_email
      == "osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
    )
    error_message = "osp_language_weekly OAuth SA must be osp-scheduler-prod — access matrix § 4.2."
  }
}

# --- Invariant 6: run.invoker bindings wire each SA → its matching job ----
# Access matrix § 4.2 — the Scheduler SA gets `roles/run.invoker` on
# each of the three run-jobs it triggers. The `name` field on each
# binding must match the run-job it's paired with, so a copy-paste
# across jobs doesn't silently grant invoke on the wrong one.

run "scheduler_run_invoker_bindings_wired_correctly" {
  command = apply

  assert {
    condition     = google_cloud_run_v2_job_iam_member.scheduler_invokes_ingest.role == "roles/run.invoker"
    error_message = "scheduler_invokes_ingest.role must be \"roles/run.invoker\" — access matrix § 4.2."
  }

  assert {
    condition     = google_cloud_run_v2_job_iam_member.scheduler_invokes_dbt.role == "roles/run.invoker"
    error_message = "scheduler_invokes_dbt.role must be \"roles/run.invoker\" — access matrix § 4.2."
  }

  assert {
    condition     = google_cloud_run_v2_job_iam_member.scheduler_invokes_language.role == "roles/run.invoker"
    error_message = "scheduler_invokes_language.role must be \"roles/run.invoker\" — access matrix § 4.2."
  }

  assert {
    condition = (
      google_cloud_run_v2_job_iam_member.scheduler_invokes_ingest.member
      == "serviceAccount:osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
    )
    error_message = "scheduler_invokes_ingest.member must be the osp-scheduler-prod SA — access matrix § 4.2."
  }

  assert {
    condition = (
      google_cloud_run_v2_job_iam_member.scheduler_invokes_dbt.member
      == "serviceAccount:osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
    )
    error_message = "scheduler_invokes_dbt.member must be the osp-scheduler-prod SA — access matrix § 4.2."
  }

  assert {
    condition = (
      google_cloud_run_v2_job_iam_member.scheduler_invokes_language.member
      == "serviceAccount:osp-scheduler-prod@oss-pulse-prod-test.iam.gserviceaccount.com"
    )
    error_message = "scheduler_invokes_language.member must be the osp-scheduler-prod SA — access matrix § 4.2."
  }

  assert {
    condition = (
      google_cloud_run_v2_job_iam_member.scheduler_invokes_ingest.name
      == google_cloud_run_v2_job.osp_ingest_prod.name
    )
    error_message = "scheduler_invokes_ingest.name must target osp_ingest_prod — access matrix § 4.2."
  }

  assert {
    condition = (
      google_cloud_run_v2_job_iam_member.scheduler_invokes_dbt.name
      == google_cloud_run_v2_job.osp_dbt_prod.name
    )
    error_message = "scheduler_invokes_dbt.name must target osp_dbt_prod — access matrix § 4.2."
  }

  assert {
    condition = (
      google_cloud_run_v2_job_iam_member.scheduler_invokes_language.name
      == google_cloud_run_v2_job.osp_language_prod.name
    )
    error_message = "scheduler_invokes_language.name must target osp_language_prod — access matrix § 4.2."
  }
}
