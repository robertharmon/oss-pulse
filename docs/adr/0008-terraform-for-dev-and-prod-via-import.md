# ADR 0008 — Terraform owns both dev and prod; dev resources adopted via `terraform import`

> **Status:** Accepted — dev-side §Implementation plan complete
> 2026-12-14 (eight steps, see Change log). Prod-side applies at
> cutover per §Cutover migration.
> **Date:** 2026-12-09
> **Authors:** Robert Harmon
> **Amends:** `docs/author_setup.md` §2.2 (dev resources will transition
> from manually created to Terraform-managed); extends
> [ADR 0002](0002-agentic-build-out-and-isolated-dev.md) §2 (the "same
> module manages both projects" shape was always the intent — this ADR
> makes that explicit and names the adoption mechanism).
>
> **Update 2026-12-14 — HashiCorp advisory scope narrowed.** HashiCorp's
> Dec 11 update to HCSEC-2026-64 clarifies that the incident affects
> **HCP Terraform (hosted)**, not the open-source Terraform CLI or
> self-hosted Terraform. Releases on `releases.hashicorp.com` were
> verified authentic; HashiCorp-maintained providers (AWS, Azure, GCP)
> were verified; the Signore1 signing key was **not** found compromised.
> The earlier Aikido claim about release-signing-key exfiltration
> (cited in §Context below) is not corroborated by HashiCorp's own
> reporting. oss-pulse uses the open-source CLI and the Google provider
> from the public registry, so the "not impacted" bucket applies.
> §Execution timing is relaxed accordingly.

## Context

**The current state is operationally inconsistent.** Dev resources
were created manually via `gcloud` and `bq` in Session 09
(2026-12-01) when Terraform wasn't yet scaffolded. Terraform was
then written (Sessions 14-15, PRs #88-#102) declaring both dev and
prod resources in a single module. But `terraform apply` has never
been run against dev — only `terraform plan` in CI. So:

- Dev resources exist in GCP from Session 09's manual creation.
- The same resources are declared in `terraform/*.tf` with
  `provider = google.dev`.
- Terraform's state for dev is empty — Terraform doesn't know the
  dev resources exist.
- Every dev-aliased resource in the module is therefore both
  "declared but not applied" and "existing but not state-tracked."

**Running `terraform apply` as-is would fail or cause harm.** It would
hit "already exists" errors on resources Session 09 created, or
worse — if Terraform's declaration drifted from reality, delete and
recreate them.

**The project's portfolio framing calls for Terraform on both envs.**
ADR 0001 names Terraform as the IaC layer; `README.md` and
`CLAUDE.md` describe the stack that way. A reviewer looking at the
repo today sees Terraform declaring dev resources and no evidence of
a dev apply — reads as "author bolted on Terraform late and didn't
finish."

**Dev is the right place to prove the Terraform story.** Dev is
reversible, cheap, and `terraform destroy`-able. Prod bring-up at
cutover is boring in exactly the proportion to how much of the apply
flow has already been exercised against dev.

**The HashiCorp CI breach** (announced 2026-12-05, advisory
HCSEC-2026-64) initially created a short-term pause on *any* Terraform
work: HashiCorp asked users to avoid automated upgrades, and a
third-party report (Aikido) claimed release signing keys were among
the exfiltrated material. **Updated 2026-12-14:** HashiCorp's Dec 11
bulletin narrows the scope to HCP Terraform, reports no evidence that
published releases or HashiCorp-maintained providers were compromised,
and states the Signore1 signing key was not compromised. The Aikido
claim is unverified by HashiCorp's own reporting. This ADR's
**decision** didn't depend on the breach; **execution timing** no
longer depends on a HashiCorp "safe to resume" statement — see
§Execution timing.

## Decision

**Terraform owns every oss-pulse GCP resource in both dev and prod.
Session 09's manually created dev resources are adopted into Terraform
state via `terraform import`, not deleted and recreated.**

Specifically:

1. **Single Terraform module manages both projects**, using the
   already-configured `google.dev` and `google.prod` provider aliases
   (`terraform/providers.tf`).
2. **Dev resources are adopted, not re-created.** `terraform import`
   runs for each existing Session 09 resource, binding the Terraform
   state entry to the already-existing GCP object. No destroy / create
   cycle on dev.
3. **From the first successful dev apply onward, dev changes go through
   PRs** — same review bar as prod. `author_setup.md` stops being the
   path for dev modifications; it becomes historical documentation
   covering the one-time Session 09 bring-up.
4. **A committed `.terraform.lock.hcl`** pins exact provider versions
   and checksums (currently missing from the repo). First
   `terraform init` in a trusted environment produces the lock; all
   subsequent `init`s are reproducible and tamper-detectable.
5. **The `author_setup.md` "manual dev creation" procedures stay in
   the doc as historical record**, with a header note pointing at this
   ADR and at the import PRs that superseded them.

## Resources to import

The six dev resources Session 09 created manually, plus the Pub/Sub
topic from §2.1 that the kill switch subscribes to:

| GCP resource | Terraform address (preliminary) | Source of truth |
|---|---|---|
| Project `oss-pulse-dev-2026` | `data.google_project.dev` | Already a `data` source — no import needed. |
| Pub/Sub topic `osp-budget-dev` | *(not declared)* | Budget-alerts topic; add declaration + import together. |
| SA `osp-builder-dev` | `google_service_account.osp_builder_dev` | `terraform/service_accounts.tf` |
| SA `osp-ci-dev` | `google_service_account.osp_ci_dev` | `terraform/service_accounts.tf` |
| SA `osp-killswitch-dev` | *(declared)* | `terraform/service_accounts.tf` |
| Bucket `osp-raw-events-dev` | `google_storage_bucket.raw_events_dev` | `terraform/buckets.tf` |
| WIF pool `github` (dev) | `google_iam_workload_identity_pool.github_dev` | `terraform/wif.tf` |
| WIF provider `github-oidc` (dev) | `google_iam_workload_identity_pool_provider.github_oidc_dev` | `terraform/wif.tf` |
| Every IAM binding Session 09 attached | various `google_*_iam_member` | `terraform/iam.tf` |

**Not imported, by design:** the `osp-killswitch-dev` Cloud Functions
gen2 resource. `killswitch.tf` (header comment, from Session 13 PR
#96) explicitly leaves the function out of Terraform because `gcloud
functions deploy --gen2` reshapes `build_config` on every invocation
and would fight an `import {}` block forever. `killswitch/deploy.sh`
keeps managing the function source in both envs; Terraform owns the
Pub/Sub topic and the surrounding IAM bindings only. This ADR's
earlier (2026-12-09) draft listed the function in the import table —
removed 2026-12-14 (see Change log).

**Datasets NOT yet created:** `osp_raw_dev` and `osp_staging_dev` don't
exist yet (only `osp_analytics_dev`, auto-created by dbt's hello-world
in Session 10). These become **fresh `terraform apply` creates**
during the first dev apply, not imports — aligning with the
`terraform/datasets.tf` declarations.

## Alternatives considered

### Alternative A — Formalize "dev = manual, prod = Terraform"

Accept the Session 09 pattern as intentional. Delete (or disable)
dev-aliased resources from Terraform. Dev changes continue via
`gcloud`/`bq` runbook steps in `author_setup.md`.

- **Pros.** No import work. No breach-timing dependency. Simpler
  Terraform module.
- **Cons.** Weakens the portfolio story (ADR 0001 says IaC for GCP;
  dev not being IaC-managed makes that claim half-true). No drift
  detection on dev. Reproducibility of dev depends on the author's
  `gcloud` muscle memory + the runbook staying up to date. Loses the
  "we can tear down + rebuild dev in 5 minutes" property. Future dev
  resources need two places edited (the gcloud runbook AND the
  Terraform code, if we want to keep the declarations warm for a
  future flip).

**Rejected because** the project is explicitly a DE portfolio piece.
"We use IaC for all cloud resources" is a stronger signal than "we
use IaC for prod only."

### Alternative B — `bq mk` the three dev datasets now as a stopgap

Create the dev datasets manually via `bq mk` to unblock M3 BQ-adapter
integration work during the HashiCorp breach pause, then `terraform
import` them along with Session 09's resources once the breach clears.

- **Pros.** Agent isn't stalled on BQ-adapter work during the breach
  pause.
- **Cons.** Mixes two tools for one job during the interim. Adds a
  resource-creation step that then gets re-ingested into Terraform —
  more surface for drift. A reviewer reading the commit history sees
  a `bq mk` blip that needs explaining. Portfolio-wise, weakens the
  "one tool, one mental model" narrative.

**Rejected because** the project has no deadline. Stalling M3 for the
breach's duration is a small cost; the cleaner narrative pays off at
portfolio-review time. Agent has non-BQ work during the pause
(polish, doc coverage, session docs).

### Alternative C — Destroy dev's Session 09 resources and let Terraform recreate them

Simple to implement — `gcloud iam service-accounts delete`,
`gcloud storage buckets delete`, etc., then `terraform apply`.

- **Pros.** Terraform state starts clean; no `import` semantics to
  learn.
- **Cons.** Loses the kill-switch drill history on the Session 09 SA.
  Loses the WIF pool, which GitHub Actions is currently configured to
  trust via the already-set `GCP_DEV_WIF_PROVIDER` repo variable —
  destroying and recreating the pool rotates its provider ID and
  invalidates CI access until the repo variable is updated too.
  Fragile at exactly the moment Terraform should feel safe.

**Rejected because** `import` is the standard way IaC adopts existing
resources in a real-world company, and demonstrating it cleanly is
higher portfolio value than destroy-and-recreate.

## Execution timing

**Amended 2026-12-14** after HashiCorp's Dec 11 update to HCSEC-2026-64
narrowed the incident's scope to HCP Terraform (see §Context).

Decision is **approved for execution** when both hold:

1. A `terraform init` in a trusted environment (author's Cloud Shell
   or a fresh GitHub Actions runner) succeeds and produces a
   `.terraform.lock.hcl`.
2. The lock file is committed to the repo via a PR.

The earlier gate on a HashiCorp "safe to resume" statement is
dropped: oss-pulse uses the open-source Terraform CLI and
HashiCorp-maintained Google provider, both of which HashiCorp's Dec
11 bulletin classifies as not impacted. The pin-with-a-lock-file
discipline is retained because it matches HashiCorp's standing
guidance and is step 1 of the implementation plan anyway.

**Until the lock file lands:** no `terraform init` outside the
trusted environment that produces it, no `terraform apply`, no
provider upgrades. `terraform plan` in CI continues against the
pinned versions already cached; it's a validation-only path and does
not pull new binaries.

**Agent work until then.** M3 BQ-adapter and downstream work stays
blocked on dev datasets, which the first dev apply creates. Agent
does non-BQ work in the meantime: session docs, red-team plans,
doc-coverage improvements, polish PRs. No `bq mk` stopgap per
Alternative B.

## Implementation plan (when execution is cleared)

Each step is one PR; each PR is reviewable in isolation; each leaves
the Terraform state in a consistent state.

1. **Lock file.** `terraform init` → commit `.terraform.lock.hcl`.
2. **Backend audit.** Create `osp-terraform-state` **in the dev
   project** (`oss-pulse-dev-2026`): versioned, uniform bucket-level
   access, public-access-prevention, lifecycle rule to delete
   noncurrent versions past the 10 newest. Add a `backend "gcs"`
   block to `terraform/backend.tf`. Run `terraform init
   -migrate-state` in Cloud Shell to wire it. See §Cutover migration
   for how state moves to a prod-owned bucket at cutover.
3. **Import PR 1 — dev SAs.** `terraform import google_service_account.osp_builder_dev ...` and the same for `osp_ci_dev` and `osp_killswitch_dev`. Confirm `terraform plan: no changes` after each.
   **Done 2026-12-14.** All three imported; Session 09 drift (display-name / description) reconciled in-place via `terraform apply -target=…`; final plan clean. First real `terraform apply` against dev. See `FOUNDATION_BACKLOG.md` C10 for details.
4. **Import PR 2 — dev bucket.** Same pattern as PR 1, single
   resource: `google_storage_bucket.raw_events_dev`. The kill-switch
   function is deliberately not Terraform-managed (see "Not imported,
   by design" note above the import table), so this step shrank to
   one resource.
   **Done 2026-12-14.** Bucket imported; drift reconciled via
   `terraform apply -target=…` — labels added (`app`, `component`,
   `env`, `managed_by`) and soft-delete turned off (`604800 -> 0`) to
   match the declaration. Final plan clean. Also surfaced: Session 09
   created `gcf-artifacts-dev` Artifact Registry repo (auto-provisioned
   by `gcloud functions deploy --gen2`) that ADR 0008's import table
   doesn't list — tracked as Step 4a follow-up.

4a. **Import PR 2a — dev gcf-artifacts Artifact Registry repo.**
    One resource: `google_artifact_registry_repository.gcf_artifacts_dev`.
    Session 09's `./deploy.sh dev …` run of the kill-switch deploy
    auto-provisioned this; Terraform declares it anyway so a fresh
    prod setup gets the labels + cleanup policy declaratively.
    Not in the 2026-12-09 original import table; added 2026-12-14
    after the bucket import surfaced it.
    **Done 2026-12-14.** Repo imported; description, labels
    (`app` / `component` / `env` / `managed_by`) and the two cleanup
    policies (KEEP 2 newest, DELETE older) reconciled via
    `terraform apply -target=…`. Final plan clean. The
    `cloud-run-source-deploy` dev repo isn't yet auto-provisioned
    (nothing has deployed to it); it'll exist after the first
    `gcloud run jobs deploy --source` against dev at M3's s2 stage,
    at which point a follow-up import (Step 4b, TBD) lands it.
5. **Import PR 3 — dev WIF pool + provider.**
   **Done 2026-12-14.** `google_iam_workload_identity_pool.dev` and
   `google_iam_workload_identity_pool_provider.dev_github` imported
   (actual resource names, not the preliminary `github_dev` /
   `github_oidc_dev` in the table above; pool ID is `github`, provider
   ID is `github-oidc`, both matching Session 09 — `wif_pool_id` and
   `wif_provider_id` defaults fixed to match before the import).
   Reconciled via `terraform apply -target=…`: pool description +
   display_name; provider description + display_name + the
   `attribute.gh_env = assertion.environment` attribute mapping
   (additive, needed for prod's GitHub Environment gating; harmless
   for dev). Final plan clean.
6. **Import PR 4 — dev IAM bindings.** The largest import batch;
   split across subjects if needed.
   **Done 2026-12-14.** All 11 dev IAM bindings imported in one pass:
   - `google_project_iam_member.author_owner_dev`
   - `google_project_iam_member.builder_dev_bigquery_data_editor`
   - `google_project_iam_member.builder_dev_bigquery_job_user`
   - `google_storage_bucket_iam_member.builder_dev_raw_bucket`
   - `google_project_iam_member.ci_dev_bigquery_data_editor`
   - `google_project_iam_member.ci_dev_bigquery_job_user`
   - `google_service_account_iam_member.ci_dev_wif`
   - `google_project_iam_member.killswitch_dev_billing_manager`
   - `google_project_iam_member.killswitch_dev_browser`
   - `google_project_iam_member.killswitch_dev_serviceusage`
   - `google_billing_account_iam_member.killswitch_dev_billing_viewer`

   No drift — Session 09's bindings matched Terraform's declarations
   exactly, so no `-target` apply needed. Final plan clean on all
   eleven.
7. **Dev apply 1 — datasets.** `terraform apply` with resources
   filtered to dataset creations. First actual `apply` to dev;
   confirms the plan→apply loop works.
   **Done 2026-12-14.** `osp_analytics_dev` imported (dbt's
   hello-world had auto-created it in Session 10, with no labels and
   no table expiration); `osp_raw_dev` and `osp_staging_dev` created
   fresh. One `terraform apply -target=…` reconciled analytics_dev's
   drift (7-day expiration, `app` / `component` / `env` / `managed_by`
   labels) and created the other two. All three verified via `bq ls`.
   First dev resources Terraform has *created* (not just adopted).
   Unblocks M3 s2, M3 `raw_ingest_audit` BQ wrapper, M4
   language-lookup sub-item (b), and D2.
8. **Dev apply 2 — remaining.** Anything else dev-aliased that's new.
   **Done 2026-12-14.** Two dev-aliased resources remained:
   `google_pubsub_topic.budget_dev` (imported; labels reconciled) and
   `google_cloud_run_service_iam_member.killswitch_dev_self_invoker`
   (imported, zero drift). The `source-deploy` dev Artifact Registry
   repo still deferred to Step 4b — it auto-provisions on the first
   `gcloud run jobs deploy --source` against dev (first M3 s2
   deploy). Final `terraform plan` on dev: 0 changes, 0 destroys.
   All eight ADR 0008 §Implementation plan steps complete; dev-side
   is fully Terraform-managed.

Each step's "done when": `terraform plan: no changes` on the dev side
of the plan output.

## Cutover migration (state bucket dev → prod)

**Amended 2026-12-14.** The access matrix §3 designs
`osp-terraform-state` as a prod-project resource with prod-SA IAM
bindings (`osp-tf-plan-prod`, `osp-tf-apply-prod`). But prod doesn't
exist during the build-out (FOUNDATION_BACKLOG C1 is `[ ]`), and
ADR 0008 Step 2 needs a backend now for the dev-import PRs.

**Chosen (Option A, 2026-12-14):** host `osp-terraform-state` in the
**dev** project (`oss-pulse-dev-2026`) during the build-out; migrate
to a prod-owned bucket at cutover.

Alternatives weighed:
- **B.** New "ops" project owning the state bucket. Cleaner blast
  radius; one more GCP project to create, bill and kill-switch.
  Rejected because dev's own kill switch already bounds blast radius
  and a third project is extra ceremony for one-person operations.
- **C.** Keep state local during the build-out, switch to gcs only at
  cutover. Simplest. Rejected because it half-defeats the ADR's
  "prove the apply flow against dev" purpose — CI's `terraform plan`
  couldn't share state with the author's Cloud Shell.

**Cutover migration (one-time, in `docs/cutover_runbook.md`):**

1. Prod project and prod SAs exist (FOUNDATION_BACKLOG C1 + M5
   Terraform landed in a dry-apply against dev).
2. Author creates `osp-terraform-state` **in the prod project**, same
   versioning / lifecycle / UBLA / PAP settings.
3. `gsutil cp -r gs://osp-terraform-state/* gs://osp-terraform-state-prod/`
   — but the bucket names must be identical, so this is actually a
   rename:
   a. `gcloud storage mv gs://osp-terraform-state gs://osp-terraform-state-dev-archive`
      (rename the dev bucket out of the way, keep as rollback).
   b. Create `osp-terraform-state` fresh in the prod project.
   c. `gsutil cp -r gs://osp-terraform-state-dev-archive/oss-pulse/ gs://osp-terraform-state/oss-pulse/`.
4. `terraform init -reconfigure` locally — points at the new bucket
   (same name, different project).
5. `terraform plan` → must show "no changes" before any apply.
6. Delete the dev-archive bucket once the first prod apply succeeds
   cleanly.

**Risk.** If the dev project's kill switch fires during the build-out
and unlinks billing, the state bucket is at risk of deletion (Google
warns resources *might be irretrievably deleted*). Mitigation: state
versioning keeps last 10 noncurrent versions, and every import is a
small discrete PR — re-running imports costs hours, not days. The
alternative (prod from day one) carries the same risk against prod's
kill switch, plus the cost of bringing prod up early.

## Follow-ups to apply after approval

- [ ] Update `docs/author_setup.md` §2 with a header note: "Session 09
      executed these manually; ADR 0008 moves dev under Terraform via
      import. This section is kept as historical reference."
- [ ] Update `CLAUDE.md` current-phase paragraph: "dev cloud resources
      now managed by Terraform" (not "created by author in Cloud
      Shell").
- [ ] Update `docs/access_matrix.md` §3 line on "the one bucket
      Terraform doesn't manage" — still correct (the state bucket is
      external), but add a sibling note that every other dev resource
      IS Terraform-managed post-ADR-0008.
- [ ] `FOUNDATION_BACKLOG.md` C10 line: note that `osp-builder-dev`
      is now Terraform-managed as of ADR 0008 execution date.
- [ ] `terraform/README.md` — document the "how to add a dev
      resource" workflow (PR, plan, review, apply via CI).
- [ ] After execution completes: amend this ADR to **Accepted** with
      the dates of each import PR.

## Consequences

**Positive.**
- One tool, one mental model for IaC. Matches the portfolio narrative.
- Drift detection on dev. `terraform plan` shows anything a human
  changed by hand.
- Reproducibility: dev can be torn down and rebuilt from Terraform
  alone.
- `terraform import` is a legitimate DE skill demonstrated cleanly.
- Prod cutover is less scary: by the time M7 runs `terraform apply`
  against prod, the same module has been applied against dev many
  times.

**Negative.**
- Dev changes have more ceremony (PR + review + apply) instead of a
  one-line `gcloud` command. Appropriate for the portfolio framing;
  minor drag for one-person operations.
- The import PRs need careful plan review — `terraform import` binds
  state but doesn't reconcile declaration drift, so a post-import
  `terraform plan` MUST show "no changes" before the PR lands.

**Neutral.**
- The `author_setup.md` manual steps stay in the doc as historical
  reference. No prose gets deleted; a header note redirects future
  readers.

## Review date

After the first dev apply succeeds end-to-end. If import PRs reveal
problems not anticipated here (e.g., a resource shape Terraform can't
import cleanly), re-open this ADR.

## Change log

- 2026-12-09 — draft; status Proposed.
- 2026-12-14 — Amended after HashiCorp's Dec 11 update to
  HCSEC-2026-64: incident scope narrowed to HCP Terraform; open-source
  CLI and HashiCorp-maintained providers verified not impacted;
  Signore1 signing key not compromised; the earlier Aikido signing-key
  claim remains uncorroborated. Header, §Context and §Execution timing
  updated: the "HashiCorp safe-to-resume" gate is dropped; the lock
  file gate remains.
- 2026-12-14 — Added §Cutover migration: state bucket hosted in the
  dev project during the build-out (Option A), migrates to a
  prod-project bucket at cutover. Step 2 rewritten to name the dev
  project and the lifecycle rule. Alternatives B (ops project) and C
  (local state) recorded.
- 2026-12-14 — Removed the kill-switch function row from the import
  table and from Step 4. `killswitch.tf`'s header comment
  (Session 13, PR #96) decided the function is not Terraform-managed;
  this ADR's first draft carried a stale assumption. Bucket Terraform
  address corrected from the preliminary `osp_raw_events_dev` to the
  real `raw_events_dev`.
- 2026-12-14 — Step 4 (Import PR 2 — dev bucket) done. Labels and
  soft-delete reconciled via `terraform apply -target=…`; final plan
  clean. Added Step 4a tracking the `gcf-artifacts-dev` Artifact
  Registry repo that surfaced as a "will be created" in the plan —
  needs its own small import PR before the broader IAM import PR.
