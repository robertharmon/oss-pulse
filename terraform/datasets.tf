# BigQuery datasets. Three layers per DECISIONS § 4 naming
# (`osp_<layer>_<env>`), landed as six resources (3 prod + 3 dev).
#
# Access is IAM-only — no `access {}` blocks here. The access matrix
# § 4.1 and § 4.2 IAM bindings land in a follow-up PR, same shape as
# the buckets PR (#89) left bucket IAM.
#
# Retention split by environment, per DECISIONS § 1 and ADR 0002 § 1:
#
# - **Prod datasets** have no dataset-level default_table_expiration.
#   Table-level partition expiration is set per table (cost_model § 5.1):
#   raw 3d, staging as a view (no retention of its own), fct_events 400d,
#   snapshot marts 30d, dims kept. Those live on the tables themselves
#   (Terraform for `raw_gharchive_events` and `raw_ingest_audit`, dbt
#   for everything else), not here.
# - **Dev datasets** have a **7-day default_table_expiration_ms** so a
#   stray table an agent creates can't accumulate storage. The B11
#   dev-dataset-expiration scanner (deferred to M5) enforces this.
#
# Labels: `component = raw | staging | analytics` per-dataset. app, env
# and managed_by flow from the provider default_labels (providers.tf)
# per cost_model § 10.

# --- Prod ---------------------------------------------------------------

resource "google_bigquery_dataset" "raw_prod" {
  provider   = google.prod
  dataset_id = "osp_raw_prod"
  location   = var.region

  labels = {
    component = "raw"
  }
}

resource "google_bigquery_dataset" "staging_prod" {
  provider   = google.prod
  dataset_id = "osp_staging_prod"
  location   = var.region

  labels = {
    component = "staging"
  }
}

resource "google_bigquery_dataset" "analytics_prod" {
  provider   = google.prod
  dataset_id = "osp_analytics_prod"
  location   = var.region

  labels = {
    component = "analytics"
  }
}

# --- Dev ----------------------------------------------------------------
#
# 7-day default_table_expiration_ms on every dev dataset bounds dev
# storage even if the 10 GB/day quota wouldn't. BigQuery treats 0 /
# unset as "no default expiration"; we want a real positive value, so
# 7 * 24 * 60 * 60 * 1000 = 604800000 ms.

locals {
  dev_default_table_expiration_ms = 7 * 24 * 60 * 60 * 1000
}

resource "google_bigquery_dataset" "raw_dev" {
  provider                    = google.dev
  dataset_id                  = "osp_raw_dev"
  location                    = var.region
  default_table_expiration_ms = local.dev_default_table_expiration_ms

  labels = {
    component = "raw"
  }
}

resource "google_bigquery_dataset" "staging_dev" {
  provider                    = google.dev
  dataset_id                  = "osp_staging_dev"
  location                    = var.region
  default_table_expiration_ms = local.dev_default_table_expiration_ms

  labels = {
    component = "staging"
  }
}

resource "google_bigquery_dataset" "analytics_dev" {
  provider                    = google.dev
  dataset_id                  = "osp_analytics_dev"
  location                    = var.region
  default_table_expiration_ms = local.dev_default_table_expiration_ms

  labels = {
    component = "analytics"
  }
}
