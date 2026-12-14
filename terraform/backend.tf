# Remote state backend.
#
# The bucket is created by hand (DECISIONS § 1; FOUNDATION_BACKLOG C3):
# the one bucket Terraform doesn't manage. Terraform binds IAM on it
# (`terraform/iam.tf`) but doesn't own its creation.
#
# Where the bucket lives during the build-out: in the DEV project
# (`oss-pulse-dev-2026`). ADR 0008 §Execution timing (amended
# 2026-12-14) chose Option A — host state in dev while M3–M5 imports
# land, migrate to a prod-owned bucket at cutover. The migration is a
# one-time `gsutil cp` + `terraform init -migrate-state`; see ADR 0008
# §Cutover migration.
#
# `prefix` namespaces oss-pulse's state within the bucket, so a future
# second project that shared the bucket would not collide. Path in the
# bucket: `oss-pulse/default.tfstate`.
#
# Backend blocks cannot read variables, so the bucket name is a literal
# here even though `variables.tf.terraform_state_bucket_name` names it.

terraform {
  backend "gcs" {
    bucket = "osp-terraform-state"
    prefix = "oss-pulse"
  }
}
