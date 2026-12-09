# terraform/

Every GCP resource the access matrix and architecture list as Terraform-managed (`docs/architecture.md` §2, "Infra"). Tests in `terraform/tests/` use mock providers.

Grants must match `docs/access_matrix.md` §4 exactly; CI diffs them. CODEOWNERS-protected. Built in roadmap M5.

## Adding a dev resource

Per [ADR 0008](../docs/adr/0008-terraform-for-dev-and-prod-via-import.md): dev resources are Terraform-managed. Workflow for a new dev resource:

1. Open a PR adding the `google_*` resource with `provider = google.dev`.
2. CI runs `terraform fmt`, `terraform validate`, and `terraform plan` against dev.
3. Author reviews the plan diff in the PR.
4. Merge → `terraform-apply` workflow (gated on the `dev-apply` Environment) applies against the dev project.
5. Author confirms `terraform plan: no changes` on the next CI run.

**Do not** `gcloud` or `bq` your way into creating a new dev resource. If something needs to exist that Terraform can't manage, that's an ADR, not a Cloud Shell command.

## Adopting an existing dev resource into state

For the one-time adoption of Session 09's manually-created resources (ADR 0008 execution plan). Pattern per resource:

1. Confirm the resource is already declared in `terraform/*.tf` with `provider = google.dev`.
2. Run `terraform import <terraform-address> <gcp-resource-id>` from a trusted environment (CI with WIF, or author's Cloud Shell).
3. Run `terraform plan` — must show "no changes" on that resource. If it shows a diff, reconcile the declaration with reality (don't let `apply` mutate the live resource).
4. Commit the state-changing step (the import itself, via the Terraform state backend); the `.tf` files don't change.
5. Next CI plan confirms "no changes" cleanly.

**Status (2026-12-09):** execution deferred until the HashiCorp CI breach advisory HCSEC-2026-64 clears. See ADR 0008 §Execution timing.
