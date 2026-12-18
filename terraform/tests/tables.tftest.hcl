# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (data_contract § 4.1 + § 4.5, cost_model § 5.1 + § 10,
# DECISIONS § 1, ADR 0002 § 1) — not reality. A failing assert here
# means the module's config drifted from the spec, not that the cloud
# did.
#
# Every run block uses `command = plan`: all invariants below read
# user-set attributes on `google_bigquery_table` resources (partition
# settings, clustering, deletion_protection, labels), none of which
# cross a resource dependency edge. No `mock_resource` block is needed.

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

# --- Invariant 1: raw_gharchive_events has 3-day partition expiration -----
# 3 * 24 * 60 * 60 * 1000 = 259200000 ms. Source: data_contract § 4.1 +
# cost_model § 5.1. GCS keeps each hour's Parquet 14 days, so a partition
# dropped at this boundary can still be reloaded with a free load job
# from the backfill twin. `time_partitioning` is a set-shaped block
# under the google v6 schema; `one()` unwraps the single block (and
# errors if more than one is ever added, which would itself be a spec
# drift worth catching).

run "raw_gharchive_events_has_three_day_partition_expiration" {
  command = plan

  assert {
    condition     = one(google_bigquery_table.raw_gharchive_events_prod.time_partitioning).expiration_ms == 259200000
    error_message = "raw_gharchive_events_prod partition expiration must be 3 days (259200000 ms) — data_contract § 4.1 + cost_model § 5.1."
  }

  assert {
    condition     = one(google_bigquery_table.raw_gharchive_events_dev.time_partitioning).expiration_ms == 259200000
    error_message = "raw_gharchive_events_dev partition expiration must be 3 days (259200000 ms) — data_contract § 4.1 + cost_model § 5.1."
  }
}

# --- Invariant 2: raw_gharchive_events partitions HOUR on created_at ------
# data_contract § 4.1 — hourly time-unit partition keyed on `created_at`.
# The partition grain has to be HOUR because ingest writes one hour's
# worth of events per Cloud Run invocation and FM-13 keys on partition
# boundaries.

run "raw_gharchive_events_partitions_hour_on_created_at" {
  command = plan

  assert {
    condition     = one(google_bigquery_table.raw_gharchive_events_prod.time_partitioning).type == "HOUR"
    error_message = "raw_gharchive_events_prod time_partitioning.type must be \"HOUR\" — data_contract § 4.1."
  }

  assert {
    condition     = one(google_bigquery_table.raw_gharchive_events_prod.time_partitioning).field == "created_at"
    error_message = "raw_gharchive_events_prod time_partitioning.field must be \"created_at\" — data_contract § 4.1."
  }

  assert {
    condition     = one(google_bigquery_table.raw_gharchive_events_dev.time_partitioning).type == "HOUR"
    error_message = "raw_gharchive_events_dev time_partitioning.type must be \"HOUR\" — data_contract § 4.1."
  }

  assert {
    condition     = one(google_bigquery_table.raw_gharchive_events_dev.time_partitioning).field == "created_at"
    error_message = "raw_gharchive_events_dev time_partitioning.field must be \"created_at\" — data_contract § 4.1."
  }
}

# --- Invariant 3: raw_gharchive_events clusters on repo_id ----------------
# data_contract § 4.1 — clustering on `repo_id` so per-repo scans
# (dashboard, marts) stay cheap even inside a single partition.

run "raw_gharchive_events_clusters_on_repo_id" {
  command = plan

  assert {
    condition     = google_bigquery_table.raw_gharchive_events_prod.clustering == tolist(["repo_id"])
    error_message = "raw_gharchive_events_prod.clustering must be [\"repo_id\"] — data_contract § 4.1."
  }

  assert {
    condition     = google_bigquery_table.raw_gharchive_events_dev.clustering == tolist(["repo_id"])
    error_message = "raw_gharchive_events_dev.clustering must be [\"repo_id\"] — data_contract § 4.1."
  }
}

# --- Invariant 4: raw_ingest_audit has no time_partitioning ---------------
# tables.tf header + data_contract § 4.5 — the audit table stays tiny
# (~730 rows/month in prod) and prod keeps every row. In dev, the
# dataset's 7-day default_table_expiration_ms bounds its storage
# (ADR 0002 § 1). Partitioning a table this small would just add
# metadata overhead. `length()` on the unset block returns 0 whether
# the schema shapes it as a list or a set.

run "raw_ingest_audit_has_no_time_partitioning" {
  command = plan

  assert {
    condition     = length(google_bigquery_table.raw_ingest_audit_prod.time_partitioning) == 0
    error_message = "raw_ingest_audit_prod must have no time_partitioning — tables.tf header + data_contract § 4.5."
  }

  assert {
    condition     = length(google_bigquery_table.raw_ingest_audit_dev.time_partitioning) == 0
    error_message = "raw_ingest_audit_dev must have no time_partitioning — tables.tf header + data_contract § 4.5."
  }
}

# --- Invariant 5: prod tables have deletion_protection on -----------------
# tables.tf — prod raw data is protected from accidental `terraform
# destroy` or `-replace` cycles. The author must flip this off
# explicitly before a prod table can be dropped.

run "prod_tables_have_deletion_protection_on" {
  command = plan

  assert {
    condition     = google_bigquery_table.raw_gharchive_events_prod.deletion_protection == true
    error_message = "raw_gharchive_events_prod.deletion_protection must be true — prod data is protected (tables.tf)."
  }

  assert {
    condition     = google_bigquery_table.raw_ingest_audit_prod.deletion_protection == true
    error_message = "raw_ingest_audit_prod.deletion_protection must be true — prod data is protected (tables.tf)."
  }
}

# --- Invariant 6: dev tables have deletion_protection off -----------------
# tables.tf — dev tables are routinely rebuilt; the dataset's 7-day
# default_table_expiration_ms is the safety net. deletion_protection
# off keeps `terraform apply` cycles cheap during build-out.

run "dev_tables_have_deletion_protection_off" {
  command = plan

  assert {
    condition     = google_bigquery_table.raw_gharchive_events_dev.deletion_protection == false
    error_message = "raw_gharchive_events_dev.deletion_protection must be false — dev is routinely rebuilt (tables.tf)."
  }

  assert {
    condition     = google_bigquery_table.raw_ingest_audit_dev.deletion_protection == false
    error_message = "raw_ingest_audit_dev.deletion_protection must be false — dev is routinely rebuilt (tables.tf)."
  }
}

# --- Invariant 7: all four tables have component = "raw" label ------------
# cost_model § 10 — the `component` label is the cost attribution key
# for billing-export breakdowns. Every table in the raw layer carries
# `component = "raw"`. `app`, `env` and `managed_by` flow in from the
# provider default_labels (providers.tf) and aren't asserted here.

run "raw_tables_have_component_raw_label" {
  command = plan

  assert {
    condition     = google_bigquery_table.raw_gharchive_events_prod.labels["component"] == "raw"
    error_message = "raw_gharchive_events_prod.labels[\"component\"] must be \"raw\" — cost_model § 10."
  }

  assert {
    condition     = google_bigquery_table.raw_gharchive_events_dev.labels["component"] == "raw"
    error_message = "raw_gharchive_events_dev.labels[\"component\"] must be \"raw\" — cost_model § 10."
  }

  assert {
    condition     = google_bigquery_table.raw_ingest_audit_prod.labels["component"] == "raw"
    error_message = "raw_ingest_audit_prod.labels[\"component\"] must be \"raw\" — cost_model § 10."
  }

  assert {
    condition     = google_bigquery_table.raw_ingest_audit_dev.labels["component"] == "raw"
    error_message = "raw_ingest_audit_dev.labels[\"component\"] must be \"raw\" — cost_model § 10."
  }
}
