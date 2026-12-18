# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (ADR 0003 § 1 ingest + dbt timeouts/resource limits,
# ADR 0006 § 1 language-lookup shape) — not reality. A failing assert
# here means the module's Cloud Run jobs config drifted from the spec,
# not that the cloud did.
#
# Every run block uses `command = plan`: all invariants below read
# user-set attributes on the three prod `google_cloud_run_v2_job`
# resources, none of which cross a resource dependency edge. The
# `service_account` on each job's inner template references
# `google_service_account.*.email` through the dep graph — deferred to
# a follow-up with `command = apply` + per-run `override_resource`
# blocks, same skip pattern the alerting file used for channel/policy
# cross-refs.
#
# Also deferred: container `image` (explicitly covered by
# `lifecycle.ignore_changes` in the config, so asserting it is low
# value) and the `ignore_changes` list itself (meta-blocks aren't
# plan-visible, so neither the block's presence nor its contents can
# be asserted here).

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

# --- Invariant 1: job names and locations (cross-cutting) -----------------
# All three jobs' names are hardcoded literals that the scheduler job's
# `http_target.uri` and the IAM bindings reference verbatim. A rename
# here silently detaches the scheduler from the job. Location is
# `var.region` (us-central1 per DECISIONS § 2 — single region).

run "cloud_run_jobs_names_and_locations" {
  command = plan

  assert {
    condition     = google_cloud_run_v2_job.osp_ingest_prod.name == "osp-ingest-prod"
    error_message = "osp_ingest_prod.name must be \"osp-ingest-prod\" — scheduler + IAM reference by literal."
  }

  assert {
    condition     = google_cloud_run_v2_job.osp_dbt_prod.name == "osp-dbt-prod"
    error_message = "osp_dbt_prod.name must be \"osp-dbt-prod\" — scheduler + IAM reference by literal."
  }

  assert {
    condition     = google_cloud_run_v2_job.osp_language_prod.name == "osp-language-prod"
    error_message = "osp_language_prod.name must be \"osp-language-prod\" — scheduler + IAM reference by literal."
  }

  assert {
    condition     = google_cloud_run_v2_job.osp_ingest_prod.location == "us-central1"
    error_message = "osp_ingest_prod.location must be \"us-central1\" — DECISIONS § 2 single region."
  }

  assert {
    condition     = google_cloud_run_v2_job.osp_dbt_prod.location == "us-central1"
    error_message = "osp_dbt_prod.location must be \"us-central1\" — DECISIONS § 2 single region."
  }

  assert {
    condition     = google_cloud_run_v2_job.osp_language_prod.location == "us-central1"
    error_message = "osp_language_prod.location must be \"us-central1\" — DECISIONS § 2 single region."
  }
}

# --- Invariant 2: no parallelism (cross-cutting) --------------------------
# ADR 0003 § 1 — these are single-execution jobs, not fan-out. A
# task_count or parallelism > 1 would start concurrent executions with
# the same semantics (two ingest runs would double-land the same hour's
# JSON; two dbt runs would race on the same marts tables).
# `template` is a set-shaped block under google v6; `one()` unwraps.

run "cloud_run_jobs_no_parallelism" {
  command = plan

  assert {
    condition     = one(google_cloud_run_v2_job.osp_ingest_prod.template).task_count == 1
    error_message = "osp_ingest_prod task_count must be 1 — ADR 0003 § 1 single-execution."
  }

  assert {
    condition     = one(google_cloud_run_v2_job.osp_ingest_prod.template).parallelism == 1
    error_message = "osp_ingest_prod parallelism must be 1 — ADR 0003 § 1 single-execution."
  }

  assert {
    condition     = one(google_cloud_run_v2_job.osp_dbt_prod.template).task_count == 1
    error_message = "osp_dbt_prod task_count must be 1 — ADR 0003 § 1 single-execution."
  }

  assert {
    condition     = one(google_cloud_run_v2_job.osp_dbt_prod.template).parallelism == 1
    error_message = "osp_dbt_prod parallelism must be 1 — ADR 0003 § 1 single-execution."
  }

  assert {
    condition     = one(google_cloud_run_v2_job.osp_language_prod.template).task_count == 1
    error_message = "osp_language_prod task_count must be 1 — ADR 0003 § 1 single-execution."
  }

  assert {
    condition     = one(google_cloud_run_v2_job.osp_language_prod.template).parallelism == 1
    error_message = "osp_language_prod parallelism must be 1 — ADR 0003 § 1 single-execution."
  }
}

# --- Invariant 3: no Cloud Run retry (cross-cutting) ----------------------
# ADR 0003 § 1 + contract § 3.3 — each job handles its own retry logic
# internally (ingest retries hours in-run, dbt runs the full build per
# invocation, language tracks progress in its cache table). A Cloud Run
# retry would start a second concurrent run with the same semantics —
# wrong for all three. The inner `template` is also set-shaped under
# google v6; `one(one(...).template)` unwraps the chain.

run "cloud_run_jobs_no_retry" {
  command = plan

  assert {
    condition     = one(one(google_cloud_run_v2_job.osp_ingest_prod.template).template).max_retries == 0
    error_message = "osp_ingest_prod max_retries must be 0 — ADR 0003 § 1; ingest retries internally (contract § 3.3)."
  }

  assert {
    condition     = one(one(google_cloud_run_v2_job.osp_dbt_prod.template).template).max_retries == 0
    error_message = "osp_dbt_prod max_retries must be 0 — ADR 0003 § 1; dbt builds per invocation."
  }

  assert {
    condition     = one(one(google_cloud_run_v2_job.osp_language_prod.template).template).max_retries == 0
    error_message = "osp_language_prod max_retries must be 0 — ADR 0003 § 1; language tracks progress in cache table."
  }
}

# --- Invariant 4: ingest resource shape -----------------------------------
# ADR 0003 § 1 — 15-minute timeout (900s), 1 vCPU, 1 GiB memory.
# `containers` is a set-shaped block under google v6, nested inside the
# inner template; `resources` is also set-shaped one level deeper.
# ("service_account on inner template crosses SA dep-edge; deferred to
# follow-up with command = apply + override_resource.")
# ("image is covered by lifecycle.ignore_changes — deploy-managed, not
# Terraform-managed; asserting it here is low value.")

run "cloud_run_job_ingest_resource_shape" {
  command = plan

  assert {
    condition     = one(one(google_cloud_run_v2_job.osp_ingest_prod.template).template).timeout == "900s"
    error_message = "osp_ingest_prod timeout must be \"900s\" — ADR 0003 § 1 (15 min)."
  }

  assert {
    condition = (
      one(one(one(one(google_cloud_run_v2_job.osp_ingest_prod.template).template).containers).resources).limits.cpu
      == "1"
    )
    error_message = "osp_ingest_prod container cpu must be \"1\" — ADR 0003 § 1."
  }

  assert {
    condition = (
      one(one(one(one(google_cloud_run_v2_job.osp_ingest_prod.template).template).containers).resources).limits.memory
      == "1Gi"
    )
    error_message = "osp_ingest_prod container memory must be \"1Gi\" — ADR 0003 § 1."
  }
}

# --- Invariant 5: dbt resource shape --------------------------------------
# ADR 0003 § 1 — 60-minute timeout (3600s), 1 vCPU, 2 GiB memory.
# dbt gets 2 GiB (vs. ingest's 1 GiB) because full-build invocations
# materialize intermediate tables in memory during the DAG walk.
# ("Same service_account / image skip as Invariant 4.")

run "cloud_run_job_dbt_resource_shape" {
  command = plan

  assert {
    condition     = one(one(google_cloud_run_v2_job.osp_dbt_prod.template).template).timeout == "3600s"
    error_message = "osp_dbt_prod timeout must be \"3600s\" — ADR 0003 § 1 (60 min)."
  }

  assert {
    condition = (
      one(one(one(one(google_cloud_run_v2_job.osp_dbt_prod.template).template).containers).resources).limits.cpu
      == "1"
    )
    error_message = "osp_dbt_prod container cpu must be \"1\" — ADR 0003 § 1."
  }

  assert {
    condition = (
      one(one(one(one(google_cloud_run_v2_job.osp_dbt_prod.template).template).containers).resources).limits.memory
      == "2Gi"
    )
    error_message = "osp_dbt_prod container memory must be \"2Gi\" — ADR 0003 § 1."
  }
}

# --- Invariant 6: language resource shape ---------------------------------
# ADR 0006 § 1 — 60-minute timeout (3600s), 1 vCPU, 512 MiB memory.
# Language only gets 512 MiB because the job is API-bound (GitHub REST
# calls, not in-process computation); giving it more memory wastes
# footprint. 60-minute timeout accommodates the weekly rescan window.
# ("Same service_account / image skip as Invariant 4.")

run "cloud_run_job_language_resource_shape" {
  command = plan

  assert {
    condition     = one(one(google_cloud_run_v2_job.osp_language_prod.template).template).timeout == "3600s"
    error_message = "osp_language_prod timeout must be \"3600s\" — ADR 0006 § 1 (60 min)."
  }

  assert {
    condition = (
      one(one(one(one(google_cloud_run_v2_job.osp_language_prod.template).template).containers).resources).limits.cpu
      == "1"
    )
    error_message = "osp_language_prod container cpu must be \"1\" — ADR 0006 § 1."
  }

  assert {
    condition = (
      one(one(one(one(google_cloud_run_v2_job.osp_language_prod.template).template).containers).resources).limits.memory
      == "512Mi"
    )
    error_message = "osp_language_prod container memory must be \"512Mi\" — ADR 0006 § 1 (API-bound)."
  }
}

# --- Invariant 7: component labels ---------------------------------------
# cost_model § 10 — every prod resource carries a `component` label so
# the billing-export breakdown can attribute spend per subsystem. A
# typo or missing label silently rolls the cost into "unlabeled".

run "cloud_run_jobs_component_labels" {
  command = plan

  assert {
    condition     = google_cloud_run_v2_job.osp_ingest_prod.labels["component"] == "ingest"
    error_message = "osp_ingest_prod.labels[\"component\"] must be \"ingest\" — cost_model § 10."
  }

  assert {
    condition     = google_cloud_run_v2_job.osp_dbt_prod.labels["component"] == "dbt"
    error_message = "osp_dbt_prod.labels[\"component\"] must be \"dbt\" — cost_model § 10."
  }

  assert {
    condition     = google_cloud_run_v2_job.osp_language_prod.labels["component"] == "language"
    error_message = "osp_language_prod.labels[\"component\"] must be \"language\" — cost_model § 10."
  }
}
