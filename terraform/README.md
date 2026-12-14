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

**Status (2026-12-14):** execution gate cleared — `.terraform.lock.hcl` committed, pinning `hashicorp/google 6.50.0` with checksums for `linux_amd64`, `darwin_amd64`, `darwin_arm64` and `windows_amd64`. Produced via `terraform init` + `terraform providers lock` in the author's Cloud Shell. HCSEC-2026-64 scope narrowed to HCP Terraform per HashiCorp's Dec 11 update (ADR 0008 Change log). Backend wired: `backend "gcs"` points at `osp-terraform-state` in the dev project (ADR 0008 §Cutover migration — state moves to a prod-owned bucket at cutover). Next: the dev-resource import PRs (ADR 0008 §Implementation plan step 3 onward).

## Provider upgrades

`versions.tf` pins `hashicorp/google` as `~> 6.0` (accept patch/minor, not a new major). `.terraform.lock.hcl` pins the specific version + checksums. To upgrade:

1. Run `terraform init -upgrade` in a trusted environment.
2. Run `terraform providers lock -platform=linux_amd64 -platform=darwin_amd64 -platform=darwin_arm64 -platform=windows_amd64` to refresh checksums for every supported platform.
3. Open a PR with the updated `.terraform.lock.hcl`. Dependabot handles routine bumps; a major bump needs its own ADR.
