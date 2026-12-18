# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (DECISIONS § 1, cost_model § 5.1 + § 10, access matrix
# IAM-only posture) — not reality. A failing assert here means the
# module's config drifted from the spec, not that the cloud did.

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

# --- Invariant 1: dev datasets have a 7-day default expiration ------------
# 7 * 24 * 60 * 60 * 1000 = 604800000 ms. Source: DECISIONS § 1 — the
# dev default expiration bounds dev storage even when agents leave stray
# tables behind.

run "dev_datasets_have_seven_day_default_expiration" {
  command = plan

  assert {
    condition     = google_bigquery_dataset.raw_dev.default_table_expiration_ms == 604800000
    error_message = "raw_dev.default_table_expiration_ms must be 7 days (604800000 ms) — DECISIONS § 1."
  }

  assert {
    condition     = google_bigquery_dataset.staging_dev.default_table_expiration_ms == 604800000
    error_message = "staging_dev.default_table_expiration_ms must be 7 days (604800000 ms) — DECISIONS § 1."
  }

  assert {
    condition     = google_bigquery_dataset.analytics_dev.default_table_expiration_ms == 604800000
    error_message = "analytics_dev.default_table_expiration_ms must be 7 days (604800000 ms) — DECISIONS § 1."
  }
}

# --- Invariant 2: prod datasets have NO dataset-level default expiration --
# Prod retention is set per-table (raw 3d, fct 400d, snapshots 30d, dims
# kept) — see cost_model § 5.1. A dataset-level default would silently
# shadow those per-table choices. `null` (unset) or 0 (explicit "no
# expiration") both satisfy BigQuery's "no default" contract.

run "prod_datasets_have_no_dataset_level_default_expiration" {
  command = plan

  assert {
    condition = (
      google_bigquery_dataset.raw_prod.default_table_expiration_ms == null
      || google_bigquery_dataset.raw_prod.default_table_expiration_ms == 0
    )
    error_message = "raw_prod must not set default_table_expiration_ms — retention is per-table (cost_model § 5.1)."
  }

  assert {
    condition = (
      google_bigquery_dataset.staging_prod.default_table_expiration_ms == null
      || google_bigquery_dataset.staging_prod.default_table_expiration_ms == 0
    )
    error_message = "staging_prod must not set default_table_expiration_ms — retention is per-table (cost_model § 5.1)."
  }

  assert {
    condition = (
      google_bigquery_dataset.analytics_prod.default_table_expiration_ms == null
      || google_bigquery_dataset.analytics_prod.default_table_expiration_ms == 0
    )
    error_message = "analytics_prod must not set default_table_expiration_ms — retention is per-table (cost_model § 5.1)."
  }
}

# --- Invariant 3: raw buckets have UBLA on --------------------------------
# Uniform bucket-level access turns object ACLs off; access matrix is
# IAM-only (buckets.tf header; access matrix § 4.1 / § 4.2).

run "raw_buckets_have_uniform_bucket_level_access" {
  command = plan

  assert {
    condition     = google_storage_bucket.raw_events_prod.uniform_bucket_level_access == true
    error_message = "raw_events_prod must have UBLA on — IAM-only posture (access matrix § 4.1 / § 4.2)."
  }

  assert {
    condition     = google_storage_bucket.raw_events_dev.uniform_bucket_level_access == true
    error_message = "raw_events_dev must have UBLA on — IAM-only posture (access matrix § 4.1 / § 4.2)."
  }
}

# --- Invariant 4: raw buckets have soft delete off ------------------------
# Raw objects are re-derivable from GH Archive, so a soft-delete window
# just adds billed storage (cost_model § 5.1). `retention_duration_seconds
# = 0` is GCS's "soft delete disabled" sentinel.

run "raw_buckets_have_soft_delete_disabled" {
  command = plan

  assert {
    condition     = google_storage_bucket.raw_events_prod.soft_delete_policy[0].retention_duration_seconds == 0
    error_message = "raw_events_prod must have soft delete off (retention_duration_seconds = 0) — cost_model § 5.1."
  }

  assert {
    condition     = google_storage_bucket.raw_events_dev.soft_delete_policy[0].retention_duration_seconds == 0
    error_message = "raw_events_dev must have soft delete off (retention_duration_seconds = 0) — cost_model § 5.1."
  }
}

# --- Invariant 5: raw buckets have the right lifecycle ages ---------------
# Prod: 14 days — enough time to re-derive an hour from GH Archive
# (cost_model § 5.1). Dev: 7 days — tighter bound on dev storage
# (DECISIONS § 1). `condition` is a set under the google v6 schema, so
# `one()` unwraps the single block (and errors if more than one is ever
# added, which would itself be a spec drift worth catching).

run "raw_buckets_have_correct_lifecycle_ages" {
  command = plan

  assert {
    condition     = one(google_storage_bucket.raw_events_prod.lifecycle_rule[0].condition).age == 14
    error_message = "raw_events_prod lifecycle age must be 14 days — cost_model § 5.1."
  }

  assert {
    condition     = one(google_storage_bucket.raw_events_dev.lifecycle_rule[0].condition).age == 7
    error_message = "raw_events_dev lifecycle age must be 7 days — DECISIONS § 1 + cost_model § 5.1."
  }
}
