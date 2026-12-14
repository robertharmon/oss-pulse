# BigQuery tables in the raw layer.
#
# Two tables × two envs = four resources:
#
# - `raw_gharchive_events` — one row per GH Archive event (data_contract
#   §4.1). Hourly time-unit partition on `created_at` with a 3-day
#   expiration (72h; FM-13 refuses an hour that would land in an
#   already-expired partition). Clustered on `repo_id`.
# - `raw_ingest_audit` — one row per ingest attempt (data_contract
#   §4.5). No partitioning, no clustering — the table stays tiny (~730
#   rows/month in prod) and prod keeps it. In dev, the dataset's 7-day
#   default_table_expiration_ms bounds its storage (ADR 0002 §1); fine
#   for test-only data.
#
# **Backfill twin not declared here.** `raw_gharchive_events_backfill`
# (contract §4.1, ADR 0003 §3) is created dynamically by ingest on the
# first `trigger=backfill` run and dropped by the author once every
# backfilled day has built and balanced. Dynamic lifecycle → not IaC.
#
# Schemas are inline per table rather than in external JSON files. The
# contract pins REQUIRED columns to non-nullable; the load job rejects
# nulls there (DECISIONS §6, fail-fast), which is the §4.1 / §4.5
# `not_null` test's backstop.
#
# Labels: `component = "raw"` per cost_model §10. `app`, `env` and
# `managed_by` flow in from the provider default_labels (providers.tf).

locals {
  # 3 days in milliseconds — raw_gharchive_events partition retention
  # (contract §4.1). GCS keeps each hour's Parquet 14 days, so a
  # partition dropped at this boundary can still be reloaded with a free
  # load job from the backfill twin.
  raw_gharchive_events_partition_expiration_ms = 3 * 24 * 60 * 60 * 1000

  raw_gharchive_events_schema = jsonencode([
    { name = "event_id", type = "STRING", mode = "REQUIRED", description = "GH Archive id. Primary key." },
    { name = "event_type", type = "STRING", mode = "REQUIRED", description = "GH Archive type. See contract §4.3 for accepted values." },
    { name = "actor_id", type = "INTEGER", mode = "REQUIRED", description = "GH Archive actor.id." },
    { name = "actor_login", type = "STRING", mode = "NULLABLE", description = "GH Archive actor.login. Can lag renames." },
    { name = "repo_id", type = "INTEGER", mode = "REQUIRED", description = "GH Archive repo.id. Clustering key." },
    { name = "repo_name", type = "STRING", mode = "NULLABLE", description = "GH Archive repo.name (owner/name). Can lag renames." },
    { name = "org_id", type = "INTEGER", mode = "NULLABLE", description = "GH Archive org.id when present." },
    { name = "org_login", type = "STRING", mode = "NULLABLE", description = "GH Archive org.login when present." },
    { name = "is_public", type = "BOOLEAN", mode = "REQUIRED", description = "GH Archive public." },
    { name = "payload", type = "STRING", mode = "NULLABLE", description = "Entire GH Archive payload, preserved verbatim as a JSON-encoded string. STRING not JSON because pyarrow has no JSON dtype and BigQuery rejects STRING-Parquet into a JSON column; `JSON_VALUE(payload, '$.key')` accepts STRING so staging extractions are unchanged." },
    { name = "created_at", type = "TIMESTAMP", mode = "REQUIRED", description = "GH Archive created_at. Event time." },
    { name = "event_hour", type = "TIMESTAMP", mode = "REQUIRED", description = "TIMESTAMP_TRUNC(created_at, HOUR). Partition key." },
    { name = "ingest_run_id", type = "STRING", mode = "REQUIRED", description = "UUID of the ingest invocation that landed the row." },
    { name = "ingested_at", type = "TIMESTAMP", mode = "REQUIRED", description = "When the row landed in BigQuery." },
  ])

  raw_ingest_audit_schema = jsonencode([
    { name = "ingest_run_id", type = "STRING", mode = "REQUIRED", description = "UUID of this attempt. Primary key." },
    { name = "event_hour", type = "TIMESTAMP", mode = "REQUIRED", description = "The hour this attempt targeted." },
    { name = "trigger", type = "STRING", mode = "REQUIRED", description = "schedule, replay or backfill." },
    { name = "attempt_number", type = "INTEGER", mode = "REQUIRED", description = "1/2/3 for schedule; 1 for replay and backfill." },
    { name = "started_at", type = "TIMESTAMP", mode = "REQUIRED", description = "Attempt start." },
    { name = "finished_at", type = "TIMESTAMP", mode = "REQUIRED", description = "Attempt end." },
    { name = "outcome", type = "STRING", mode = "REQUIRED", description = "success | missing | failed." },
    { name = "failure_mode", type = "STRING", mode = "NULLABLE", description = "FM-nn when outcome != success." },
    { name = "http_status", type = "INTEGER", mode = "NULLABLE", description = "Last HTTP status from GH Archive." },
    { name = "bytes_downloaded", type = "INTEGER", mode = "NULLABLE", description = "Compressed bytes received." },
    { name = "lines_read", type = "INTEGER", mode = "NULLABLE", description = "Events read from the file." },
    { name = "parquet_rows", type = "INTEGER", mode = "NULLABLE", description = "Rows written to the Parquet file." },
    { name = "rows_loaded", type = "INTEGER", mode = "NULLABLE", description = "From the load job statistics." },
    { name = "gcs_uri", type = "STRING", mode = "NULLABLE", description = "The Parquet file written, on success." },
    { name = "bq_load_job_id", type = "STRING", mode = "NULLABLE", description = "The raw load job, on success." },
    { name = "error_message", type = "STRING", mode = "NULLABLE", description = "First 1,000 characters. Never contains credentials." },
  ])
}

# --- raw_gharchive_events -------------------------------------------------

resource "google_bigquery_table" "raw_gharchive_events_prod" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.raw_prod.dataset_id
  table_id   = "raw_gharchive_events"

  deletion_protection = true

  schema = local.raw_gharchive_events_schema

  time_partitioning {
    type          = "HOUR"
    field         = "created_at"
    expiration_ms = local.raw_gharchive_events_partition_expiration_ms
  }

  clustering = ["repo_id"]

  labels = {
    component = "raw"
  }
}

resource "google_bigquery_table" "raw_gharchive_events_dev" {
  provider   = google.dev
  dataset_id = google_bigquery_dataset.raw_dev.dataset_id
  table_id   = "raw_gharchive_events"

  # Dev tables are routinely rebuilt via `terraform apply`; the dataset's
  # 7-day default_table_expiration_ms is a safety net, not a design
  # constraint. deletion_protection off to keep `terraform apply` cycles
  # cheap during build-out.
  deletion_protection = false

  schema = local.raw_gharchive_events_schema

  time_partitioning {
    type          = "HOUR"
    field         = "created_at"
    expiration_ms = local.raw_gharchive_events_partition_expiration_ms
  }

  clustering = ["repo_id"]

  labels = {
    component = "raw"
  }
}

# --- raw_ingest_audit -----------------------------------------------------

resource "google_bigquery_table" "raw_ingest_audit_prod" {
  provider   = google.prod
  dataset_id = google_bigquery_dataset.raw_prod.dataset_id
  table_id   = "raw_ingest_audit"

  deletion_protection = true

  schema = local.raw_ingest_audit_schema

  labels = {
    component = "raw"
  }
}

resource "google_bigquery_table" "raw_ingest_audit_dev" {
  provider   = google.dev
  dataset_id = google_bigquery_dataset.raw_dev.dataset_id
  table_id   = "raw_ingest_audit"

  deletion_protection = false

  schema = local.raw_ingest_audit_schema

  labels = {
    component = "raw"
  }
}
