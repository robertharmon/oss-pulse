# GCS buckets. Two data buckets here; the Terraform state bucket
# (`osp-terraform-state`) is created by hand by the author (DECISIONS § 1,
# access matrix § 3 — "the one bucket Terraform doesn't manage").
#
# Access is IAM-only: both buckets land `uniform_bucket_level_access = true`
# so object ACLs are off. The access matrix § 4.1 and § 4.2 IAM bindings
# land in a follow-up PR (no IAM resources in this one — bucket shape
# first, grants next).
#
# Each bucket's `component` label is set alongside the provider's
# `default_labels` (app, env, managed_by — see providers.tf). `component`
# feeds the cost_model § 10 attribution story.

# Prod raw landing — one Parquet per hour, 14-day lifecycle. The
# recovery copy from which an hour can be reloaded with a free load job
# (cost_model § 5.1). Soft delete off: both the file and its rows are
# re-derivable from GH Archive, so a 7-day soft-delete window would just
# add billed storage.
resource "google_storage_bucket" "raw_events_prod" {
  provider = google.prod
  name     = "osp-raw-events-prod"
  location = var.region

  uniform_bucket_level_access = true

  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = 14
    }
  }

  soft_delete_policy {
    retention_duration_seconds = 0
  }

  labels = {
    component = "ingest"
  }
}

# Dev raw landing — same shape, shorter retention. 7 days bounds dev
# storage even if the 10 GB/day quota wouldn't (cost_model § 5.1,
# DECISIONS § 1 — dev default table expiration + bucket lifecycle
# together bound dev storage without needing the kill switch).
resource "google_storage_bucket" "raw_events_dev" {
  provider = google.dev
  name     = "osp-raw-events-dev"
  location = var.region

  uniform_bucket_level_access = true

  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = 7
    }
  }

  soft_delete_policy {
    retention_duration_seconds = 0
  }

  labels = {
    component = "ingest"
  }
}
