# Foundation Backlog

> The ordered list of work that must happen **before** oss-pulse starts
> ingesting data. Each item has an owner (currently all solo), a clear "done"
> criterion, and a status marker. Work the list top-to-bottom; mark items
> complete as they land.
>
> **This file is the canonical source of truth for where the foundation
> phase stands.** Every session starts by reading it and ends by updating it.
>
> **Since 2026-11-11 the build-out is agentic**
> ([ADR 0002](docs/adr/0002-agentic-build-out-and-isolated-dev.md)):
> - Dev and prod are separate, capped GCP projects.
> - Pipeline building proceeds against dev once Phases A and B are done.
>   It doesn't wait for the rest of Phases C and D.
> - Phase C items marked *(author)* need the author's accounts and are done
>   by the author. See [`docs/author_setup.md`](docs/author_setup.md).

Status markers:
- `[ ]` not started
- `[~]` in progress
- `[x]` done
- `[-]` deliberately skipped (with reason)

---

## Phase A — Foundation documents

Documents that make implicit assumptions explicit. Written before any code
or cloud resources so every subsequent choice has something to check against.

- [x] **A1. README.md one-pager** — the "what and why" the whole repo serves.
  Done when: a stranger reading only the README understands what oss-pulse
  is, what questions it answers, and what's in scope.

- [x] **A2. DECISIONS.md v1** — operating decisions (GCP account, region,
  environments, naming, secrets, error handling, resource management, testing,
  branching, scope boundaries). Already drafted; needs to land as a file.
  Done when: committed to the repo with the $0 budget edit applied.

- [x] **A3. FOUNDATION_BACKLOG.md** — this file. Done when: committed and
  reviewed; subsequent sessions open by reading it.

- [x] **A4. ADR 0001 — tech stack & rationale** — why BigQuery over
  Snowflake/Databricks, why dbt, why Cloud Scheduler + Cloud Run over
  Airflow/Kestra, why Terraform. Michael Nygard ADR format
  (`Context / Decision / Consequences`). Done when: committed under
  `docs/adr/0001-tech-stack.md`.

- [x] **A5. Architecture doc + diagram** — `docs/architecture.md`. System
  diagram, component responsibilities, data flow narrative, failure
  boundaries, security boundaries. ASCII diagram is fine; hand-drawn PNG is
  fine. Done when: a reader can trace one record from GH Archive to the
  Streamlit chart without reading any other doc.

- [x] **A6. CONVENTIONS.md** — naming (adapted from color-analytics'
  conventions), SQL style, Python style, branch names, commit format, PR
  titles, when comments are required. Done when: committed; subsequent code
  review decisions reference it.

- [x] **A7. Data contract** — `docs/data_contract.md`. Upstream sources
  (GH Archive) with known SLAs and failure modes, tables we produce (grain,
  freshness, columns), downstream consumers (the Streamlit dashboard,
  initially — ourselves). Versioning rule: how we add/deprecate columns.
  Done when: every mart table has a contract entry before it's built.

- [x] **A8. Access matrix** — `docs/access_matrix.md`. Who/what can read and
  write each dataset, bucket, secret, and Terraform state. Even solo, this
  defines the service-account roles. Done when: Terraform IAM later
  implements exactly this table.

- [x] **A9. On-call & incident runbook** — `RUNBOOK.md`. Alert routing
  (Discord webhook), incident template (timeline, impact, root cause,
  follow-ups), severity levels with concrete examples. Starts mostly empty;
  grows with every real incident. Done when: committed and ready to accept
  entries.

- [x] **A10. 90-day roadmap** — `docs/roadmap.md`. Milestones for months 1,
  2, 3 with measurable "done" criteria for each. Done when: committed and
  reviewed; serves as the content-phase sequencer after foundation ends.

  **Inputs to fold in** (gaps found 2026-11-11 that no backlog item covers):
  - **Agentic build-out plan** — TDD + verifier workflow, `build/agentic`
    integration branch, no-billing sandbox dev project, staged manual
    cutover. This is the content-phase operating model; record it via ADR
    + DECISIONS §1/§3 updates.
  - **Ingest ADR** — scheduler offset (`5 * * * *` has ~0 margin; see
    `docs/data_contract.md` §8) and initial backfill window.
  - **`raw_ingest_audit` table + miss-rate alert job** (contract §3.3) —
    not yet in `docs/architecture.md`.
  - **`primary_language` source** (contract §5.7) — GitHub API + token in
    Secret Manager, or NULL. Two marts depend on it.
  - **Great Expectations on raw** — promised by ADR 0001 and README; no
    item yet.
  - **Cloud Run services, Scheduler job, alert policy in Terraform** — C5
    covers buckets/datasets/SAs/secrets only.
  - **Deploy workflow** — nothing builds/deploys services on merge (C6 is
    Terraform-only).
  - **Production alert path** — C8 proves CI → Discord, not Cloud Logging →
    Discord.
  - **Apply A11's approved decisions** (`docs/cost_model.md` §8) to
    `architecture.md`: daily dbt via its own Scheduler job, retention
    instead of "keep forever", ingest no longer invokes dbt. (Contract,
    access matrix and runbook are updated right after A11.)
  - **`architecture.md` drift** — still says Docker/Artifact Registry
    (contradicts DECISIONS §10), 0.5–1 GB files (measured 2–14 MB),
    PushEvent in trending, "Cloud Run auto-retries 3×" (retries live on
    the Scheduler job), and "data contract not yet written". Also from
    the access matrix: §7 has dbt reading the bucket (it doesn't), a
    "reviewer" SA (dropped), "no human access in prod" (the solo author
    is Owner), and line ~135 puts the Streamlit key in Secret Manager
    (it lives in Streamlit secrets). Line ~97 calls dbt a Cloud Run "job";
    the matrix assumes a service. Pick one in the ingest ADR.
  - ~~**License + making the repo public**~~ — stale: the repo is public
    with an MIT license since its first commit (Session 04).
  - **v1 "done" definition** — when is the project finished?
  - **`ROADMAP.md` duplication** — the "When this backlog is empty" step 2
    copies `docs/roadmap.md` to a second file; keep one.

- [x] **A11. Budget & cost model** — `docs/cost_model.md`. Expected monthly
  spend by service (should be $0), the BigQuery scan quota, cost-alerting
  mechanism, attribution via labels. Done when: committed, and the quotas it
  references match what Terraform will apply in Phase C.

- [x] **A12. Security posture doc** — `docs/security.md`. Data classes
  handled (all public here — label each source), secrets rotation policy,
  audit logging posture, incident disclosure path. Done when: committed, and
  informs the Secret Manager + IAM wiring in Phase C.

- [x] **A13. Solo-project ways-of-working** — `docs/ways_of_working.md`.
  The solo analog of a team's engineering agreements: session cadence,
  self-review discipline, when to interrupt a session vs. ship-and-move-on,
  what "done" means for a solo PR. Done when: committed; subsequent sessions
  reference it when scope creeps.

- [x] **A14. CLAUDE.md — Claude Code project orientation** — `CLAUDE.md`
  at the repo root. Short file that orients a new Claude Code session on
  the project: pointer to `FOUNDATION_BACKLOG.md` as the task tracker,
  pointer to `DECISIONS.md` for locked choices, pointer to `OPEN_LOOPS.md`
  for ad-hoc chores, pointer to `docs/adr/` for rationale, workflow
  reflexes (branch names, commit style, no AI-attribution rule),
  current-phase reminder. Done when: committed at repo root. _Added
  retroactively 2026-10-06 to close the "how does a new session know
  what to do" gap; realized after A4 landed._

## Phase B — Repo scaffolding

The dressed-but-empty repo. Every tool and gate that will protect subsequent
code lands here, even when there's no code to protect yet. "Walking
skeleton": all guardrails on, no content.

- [x] **B1. Folder skeleton** — top-level directories (`ingest/`, `dbt/`,
  `dashboard/`, `terraform/`, `tests/`, `docs/`, `.github/`) with one-line
  READMEs explaining what belongs in each. Done when: a stranger knows where
  any file type goes without asking.

- [x] **B2. `.gitignore`** — Python, Terraform state, dbt artifacts, secrets,
  notebook checkpoints, OS cruft. Done when: committed; nothing in those
  categories can be accidentally staged.

- [x] **B3. Python toolchain** — `pyproject.toml`, `uv` as package manager,
  `ruff` (lint + format), `mypy` strict, `pytest` + `pytest-cov`. Done when:
  `uv run ruff check .`, `uv run mypy .`, and `uv run pytest` all pass on
  a dummy module.

- [x] **B4. SQL toolchain** — `sqlfluff` with the BigQuery dialect, config in
  `.sqlfluff`. Done when: `sqlfluff lint` runs cleanly against a trivial
  `.sql` file.

- [x] **B5. Pre-commit hooks** — `.pre-commit-config.yaml` running ruff,
  mypy, sqlfluff, and `gitleaks` on changed files. Done when:
  `pre-commit install` wired, a staged test commit catches a planted bad
  file.

- [x] **B6. CI workflow stubs** — `.github/workflows/ci.yml` with stub jobs
  for lint-python, typecheck, lint-sql, test-python, terraform-fmt,
  terraform-validate, and secret-scan. Each passes trivially on an empty
  repo. Done when: a dummy PR shows all seven jobs green.

- [x] **B7. Branch protection** — `main` protected: require PR, require
  passing CI, no self-approval dismissal, no force pushes, require signed
  commits (nice-to-have). Done when: trying to push directly to `main` is
  rejected. _Completed 2026-10-05 ahead of schedule, immediately after the
  initial push, via a GitHub ruleset named `protect-main` (Active). Rule
  set requires PR, blocks force pushes, restricts deletions. Status-check
  requirements will be added once CI jobs exist (B6)._

- [x] **B8. PR template** — `.github/pull_request_template.md` with what
  changed, why, how tested, breaking changes, rollback plan. Done when: PRs
  auto-populate.

- [x] **B9. CODEOWNERS** — even if just you, the right habit. Done when:
  committed.

- [x] **B10. ADR template** — `docs/adr/0000-template.md` for future ADRs.
  Done when: committed and referenced by ADR 0001.

- [x] **B11. Verifier tooling and branch rules** — the machinery that
  makes agent work trustworthy (ADR 0002 §3, §5). Includes:
  - red-proof check (S10 #41, drilled 2026-12-03);
  - no-mixed-commits check (S10 #39, drilled 2026-12-03);
  - failure-mode coverage (S10 #40, drilled 2026-12-03);
  - executable-docs runner (S10 #43, drilled 2026-12-03);
  - workflow-policy check (S10 #38, drilled 2026-12-03);
  - `full_refresh: false` scanner (S29 #185);
  - contract ↔ `schema.yml` diff (S29 #187);
  - `dbt build --empty` CI job (S30 #186);
  - subagent definitions in `.claude/agents/` (S10 #46);
  - the lock hook, widened for red-team S29 #188 (S10 #46);
  - the `build/agentic` ruleset and CODEOWNERS (S04/S10).

  **Access matrix ↔ Terraform diff** + retention / soft-delete / cleanup
  / dev-dataset-expiration scanners **deferred past v1** per 2026-12-07
  roadmap change log — CODEOWNERS + author-review covers drift at
  solo-author scale. Author-side: drill PRs + required-check-list
  additions for the three M4 verifiers remain (same pattern as M2 drills).

## Phase C — Cloud bootstrap

The one unavoidable manual action (create a GCP project + a bootstrap
service account), then everything else is Terraform. By the end of this
phase, the cloud account mirrors what the operating docs promise.

- [~] **C1. GCP projects created** *(author)* — dedicated Google account;
  dev project `oss-pulse-dev-<yyyy>` and prod project `oss-pulse-<yyyy>`
  per DECISIONS.md §1; billing linked; budget alerts at $1 and $5. Done
  when: both projects exist and billing alerts are live.
  - **Dev done (S09):** `oss-pulse-dev-2026` live, billing linked, budget
    + alerts configured.
  - **Prod:** waits for cutover per ADR 0002 — cost discipline keeps
    prod at $0 until there's deployable code.

- [x] **C2. BigQuery scan quota** *(author)* — custom quota at 10 GB/day
  per project per DECISIONS.md §1. Done when: a deliberate 11 GB `SELECT`
  is rejected.
  - **Dev done:** 10 GB/day custom quota enforced; tripped multiple
    times in practice (S27 four-marts quota incident, S29 merge-velocity
    incident). Rejection shape: `Custom quota exceeded for
    QueryUsagePerDay`.
  - **Prod:** at cutover.

- [x] **C3. Terraform remote state bucket** — GCS bucket for Terraform
  state, versioned, lifecycle-protected. The one bucket Terraform doesn't
  manage. Done when: `terraform init` points at it.
  - **Done 2026-12-14:** bucket created by hand in the dev project per
    ADR 0008 §Cutover migration (Option A — host in dev during
    build-out, migrate to prod at cutover). Settings: us-central1,
    UBLA on (locks 2027-03-14), PAP enforced, versioning on, lifecycle
    deletes noncurrent versions past the 10 newest. `terraform/backend.tf`
    wires `backend "gcs"`; `terraform init` in Cloud Shell confirmed
    "Successfully configured the backend 'gcs'!". Migration to a
    prod-owned bucket happens at cutover.

- [x] **C4. Terraform repo structure** — `terraform/` with `main.tf`,
  `variables.tf`, `outputs.tf`, `providers.tf`, `versions.tf`. Done when:
  `terraform fmt` and `terraform validate` pass in CI. _Done 2026-12-07
  (Session 13, PR #88). First C5 subject (raw-events buckets) landed
  in PR #89 the same day._

- [~] **C5. Terraform-managed foundation** — GCS data bucket (empty),
  BigQuery datasets (`osp_raw_dev`, `osp_staging_dev`, `osp_analytics_dev`,
  and the `_prod` versions), service accounts per access matrix, Secret
  Manager entries (placeholder values). Done when: `terraform apply`
  succeeds end-to-end from a clean clone.
  - **Dev:** all 8 C5 subjects landed across S13-S15 + S14 BQ tables.
    `terraform/` declares buckets, datasets, 14 SAs, IAM + WIF, Cloud Run
    jobs, Scheduler jobs, Artifact Registry + cleanup policy, killswitch,
    alerting policy. ADR 0008 executed dev-side S19.
  - **Prod apply:** at cutover (ADR 0002 §4).

- [~] **C6. Terraform CI** — `.github/workflows/terraform.yml` runs
  `terraform plan` on PRs and `terraform apply` on merge to main. Done when:
  a trivial Terraform change opens as a PR, shows the plan in the PR, and
  applies on merge.
  - **Dev CI:** `terraform fmt` + `terraform validate` live in `ci.yml`
    since S10. `plan` / `apply` against prod need prod to exist, so they
    first run at cutover through `prod-plan` / `prod-apply` Environments.
    `terraform test` under `terraform/tests/` not yet authored
    (in-scope before cutover; low risk at solo-author scale).

- [~] **C7. Secrets wired** — real values populated in Secret Manager
  (Discord webhook URL at minimum); GitHub Actions secrets configured to
  authenticate CI to GCP (preferring Workload Identity Federation over
  long-lived keys). Done when: a CI job can read a secret end-to-end.
  - **WIF to dev BQ:** live since S09 (`GCP_DEV_WIF_PROVIDER` +
    `GCP_DEV_CI_SA`), exercised by `dbt-pr-check` and `dbt-build-dev`.
  - **Secret shells in Terraform:** declared (`osp_github_token`,
    `osp_discord_webhook`, `osp_dashboard_key`) as empty.
  - **Real values:** populated at cutover.

- [~] **C8. Alerting webhook end-to-end** — a dummy workflow failure posts
  to Discord. Done when: a planted failure in CI results in a Discord message
  within 1 minute.
  - **Status.** `alerting_router/` package + `terraform/alerting.tf`
    declare the router (prod-side, fires at cutover). CI → Discord smoke
    test workflow landed S35 (`.github/workflows/ci-alerts.yml`); closes
    the agent-side half. Author populates `DISCORD_WEBHOOK_URL` in the
    `ci-alerts` environment, runs the smoke test once — then this flips
    to `[x]`.

- [x] **C9. Billing kill switch** *(author deploys; agent writes the
  function)* — budget → Pub/Sub → Cloud Run function that unlinks billing,
  on each project (DECISIONS §1). Done when: a simulated over-budget
  notification unlinks billing on the dev project, and re-linking restores
  it.
  - **Dev done (S10):** code, tests, and deploy script in #42; author
    deployed and ran the drill. Live before all subsequent dev BQ work.
    `killswitch.tf` migrates the function to Terraform ownership.
  - **Prod:** same code deploys to prod at cutover per the runbook.

- [x] **C10. Dev build identity** *(author)* — the dev-only
  `osp-builder-dev` service account, created and granted per the access
  matrix §4.1 (ADR 0002 §2 as amended by [ADR 0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md)).
  No bot accounts: the agent machine holds no GCP credential, and
  `osp-builder-dev` is only attached to the dev Cloud Run jobs on their
  first test runs — no user impersonates it. Done when: the service
  account exists with `bigquery.dataEditor` + `bigquery.jobUser` on the
  project and `storage.objectUser` on `osp-raw-events-dev`, and the
  author confirms the agent machine has no `gcloud` login.
  - **Done 2026-12-14:** SA created manually in Session 09 with the
    right grants; agent-machine `gcloud`-less confirmed. Imported into
    Terraform state per [ADR 0008](docs/adr/0008-terraform-for-dev-and-prod-via-import.md)
    §Implementation plan step 3 (Import PR 1 — dev SAs) alongside
    `osp-ci-dev` and `osp-killswitch-dev`. One `terraform apply
    -target=…` reconciled display-name / description drift from Session
    09 (in-place updates, no destroy / recreate — WIF trust and killswitch
    history preserved). Final `terraform plan` clean on all three.

## Phase D — Walking-skeleton smoke test

One PR that touches every surface the project will use for the next 4
months. Any surface misconfigured gets caught here, with nothing at stake.

- [x] **D1. Hello-world Python module** — `ingest/hello.py` with a trivial
  function and a passing unit test. Done when: lint, typecheck, and test
  pass in CI.

- [x] **D2. Hello-world dbt model** — a `SELECT 1 AS n` model in a sandbox
  dataset. Done when: `dbt build` runs in CI against the dev dataset.
  - **Done 2026-12-03 (verified green 2026-12-16):** scaffold landed in
    PR #61 (Session 10) — `dbt/dbt_project.yml`, env-driven
    `dbt/profiles.yml` (`DBT_PROJECT`, `DBT_DATASET`), `models/hello/
    hello_world.sql`, and the `dbt-build-dev` CI job authenticating via
    Workload Identity Federation (`vars.GCP_DEV_WIF_PROVIDER` +
    `vars.GCP_DEV_CI_SA`) — no key files. Job ran green on the first
    build, auto-creating `osp_analytics_dev` bare (which ADR 0008 Step
    7 later imported). Confirmed still green on PR #166 (ci/dbt-build-dev
    green, 29s). Tracker flipped from `[ ]` to `[x]` in Session 26.

- [ ] **D3. Hello-world Terraform change** — a label update on the data
  bucket, opened as a PR. Done when: the PR shows a `terraform plan` diff,
  passes CI, and applies on merge.

- [x] **D4. Deliberate CI failure drill** — one PR that intentionally
  breaks a lint rule to confirm the gate rejects it. Done when: CI goes red
  on that PR, green after the fix.

- [ ] **D5. Deliberate incident drill** — a planted failure fires the
  Discord webhook; log the "incident" in RUNBOOK.md using the template. Done
  when: RUNBOOK.md has its first (synthetic) entry.

---

## When this backlog is empty

The foundation phase is complete. oss-pulse moves from "scaffolding only" to
"building content." At that point:

1. Archive this file to `docs/foundation_backlog_closed.md` for provenance.
2. `docs/roadmap.md` becomes the only tracker. (No second `ROADMAP.md`
   copy; one roadmap is enough.)
3. Continue with the roadmap's next milestone.

---

## Change log

| Date | Change |
|---|---|
| 2026-10-05 | Initial draft created at repo bootstrap. |
| 2026-10-05 | B7 (branch protection) closed early via `protect-main` ruleset. |
| 2026-10-05 | A4 (ADR 0001 — tech stack) and B10 (ADR template) closed together. |
| 2026-10-06 | A14 added retroactively — project CLAUDE.md for session orientation. |
| 2026-10-05 | A5 (architecture doc + diagram) closed. |
| 2026-10-06 | A6 (CONVENTIONS.md) closed. |
| 2026-10-07 | A7 (data contract) closed. |
| 2026-11-11 | Agentic build-out adopted (ADR 0002): header note added, B11 (verifier tooling) added, C1/C2 marked author-only and C1 split into two projects, C9 (kill switch) and C10 (agent identities) added. |
| 2026-11-11 | A8 (access matrix) closed. |
| 2026-11-11 | A9 (runbook) closed. |
| 2026-11-18 | A11 (cost model) closed; its four decisions approved. A10 input on storage retention replaced by "apply A11 decisions to architecture.md". |
| 2026-11-18 | A12 (security posture) closed. |
| 2026-11-18 | A10 (roadmap, `docs/roadmap.md`) and A13 (ways of working) closed, both approved by the author. Phase A is complete. |
| 2026-11-18 | B1–B6, B8, B9 closed (PRs #27–#29, #32–#34, #36), each with a planted-bad-input drill; D1 (walking-skeleton module passes lint, type check and tests in CI) and D4 (CI red on a planted lint error, then green; PR #35, closed unmerged) closed. |
| 2026-11-18 | B11 in progress: red proof, no-mixed-commits, failure-mode coverage (shrink-only baseline), executable docs, workflow policy, subagent definitions and the lock hook landed (#38–#41, #43), then were independently audited (#46). C9 in progress: function, tests and deploy script landed (#42); deploy and drill are the author's. |
| 2026-11-20 | [ADR 0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md): C10 "Agent identities" simplified to just `osp-builder-dev`. No bot Google or bot GitHub accounts. |
| 2026-12-03 | B11 required-check drills done for all five M2 verifiers (workflow-policy, failure-mode-coverage, doc-commands, commit-paths, red-proof). B11 stays `[~]` pending M4 (contract↔schema.yml, `full_refresh: false`, `dbt build --empty`) and M5 (access matrix↔Terraform, retention/soft-delete/cleanup-policy, dev-dataset-expiration) verifiers. |
| 2026-12-07 | C4 (Terraform repo structure) closed. Session 13's PR #88 landed `terraform/` with versions / providers / variables / main / outputs; CI's `terraform-fmt` and `terraform-validate` jobs green. First C5 subject — raw-events buckets, prod + dev — landed in PR #89 the same day. |
| 2026-12-07 | ADR 0007 cascade: Slack → Discord in C5 (secret shell name) and C7/C8 wording. Record secret now `osp_discord_webhook_url`; CI alert destination stays a webhook, just a different host. |
| 2026-12-07 | C5 progressed 7 of 8 subjects (Session 14): datasets (#91), service accounts (#92), secret shells (#93), IAM + WIF (#96), Cloud Run jobs + Scheduler (#97), Artifact Registry (#98). Remaining: 6b kill-switch Terraform migration and 8 Cloud Logging alert policy + Discord router. |
| 2026-12-07 | B11 M5-deferred verifier trio (access matrix ↔ Terraform, retention / soft-delete / cleanup-policy, dev-dataset-expiration) deferred past v1. Process controls (matrix preamble, CODEOWNERS, author-reviews-every-PR) cover drift catching at solo-author scale. Full reasoning in `docs/roadmap.md` M5 B11 bullet. |
| 2026-12-14 | C3 (Terraform remote state bucket) closed. Bucket created by hand in the dev project per ADR 0008 §Cutover migration (Option A); `terraform/backend.tf` wires the gcs backend; `terraform init` confirmed the backend. First concrete step of ADR 0008 §Implementation plan done. Next: dev SA import PR. |
| 2026-12-14 | C10 (dev build identity) closed. ADR 0008 §Implementation plan step 3 (Import PR 1 — dev SAs) done: three dev SAs (`osp-builder-dev`, `osp-ci-dev`, `osp-killswitch-dev`) imported into Terraform state. One `terraform apply -target=…` reconciled Session 09 display-name / description drift in-place; final `terraform plan` clean. First real `terraform apply` against dev — the dev-first proof-of-flow goal from ADR 0008 Alternatives §A reached for the first time. Next: Step 4 (dev bucket + kill-switch function import). |
| 2026-12-14 | ADR 0008 §Implementation plan step 4 (Import PR 2 — dev bucket) done. `google_storage_bucket.raw_events_dev` imported; labels (`app` / `component` / `env` / `managed_by`) and soft-delete-off reconciled via `terraform apply -target=…`; final plan clean. Kill-switch function removed from the import table — not Terraform-managed by design (Session 13 PR #96 / `killswitch.tf` header). Surfaced: `gcf-artifacts-dev` Artifact Registry repo needs import; tracked as new Step 4a in ADR 0008. |
| 2026-12-14 | ADR 0008 §Implementation plan step 4a (Import PR 2a — gcf-artifacts dev) done. `google_artifact_registry_repository.gcf_artifacts_dev` imported; description, labels and cleanup policies reconciled via `terraform apply -target=…`; final plan clean. `cloud-run-source-deploy` dev repo deferred to Step 4b (needs first `gcloud run jobs deploy --source` to auto-provision). |
| 2026-12-14 | ADR 0008 §Implementation plan step 5 (Import PR 3 — dev WIF pool + provider) done. Two Terraform fixes landed first: `wif_pool_id` default `oss-pulse-gh` → `github` and `wif_provider_id` default `github` → `github-oidc` to match Session 09's live IDs. Then `google_iam_workload_identity_pool.dev` and `google_iam_workload_identity_pool_provider.dev_github` imported; descriptions, display_names, and the `attribute.gh_env` mapping reconciled via `terraform apply -target=…`; final plan clean. Next: Step 6 (Import PR 4 — dev IAM bindings, the largest batch). |
| 2026-12-14 | ADR 0008 §Implementation plan step 6 (Import PR 4 — dev IAM bindings) done. All 11 dev IAM bindings imported in one pass (author owner, 3× builder, 3× CI, 4× killswitch). **Zero drift** — Session 09's bindings matched Terraform's declarations exactly, no `-target` apply needed. Final plan clean. Steps 1–6 of ADR 0008 §Implementation plan complete; Steps 7–8 (dataset creates + any remaining dev-aliased resources) remain. |
| 2026-12-14 | ADR 0008 §Implementation plan step 7 (Dev apply 1 — datasets) done. `osp_analytics_dev` imported (dbt's hello-world had created it bare in Session 10); `osp_raw_dev` and `osp_staging_dev` created fresh via `terraform apply -target=…`. First dev resources Terraform *created* (not just adopted). **Unblocks M3 s2, M3 `raw_ingest_audit` BQ wrapper, M4 language-lookup sub-item (b), and D2** — the whole dev-BQ cohort that's been waiting. |
| 2026-12-14 | ADR 0008 §Implementation plan step 8 (Dev apply 2 — remaining) done. `google_pubsub_topic.budget_dev` imported (labels reconciled via apply) and `google_cloud_run_service_iam_member.killswitch_dev_self_invoker` imported (zero drift). Final dev plan: 0 changes, 0 destroys. **ADR 0008 §Implementation plan dev-side complete — all 8 steps.** ADR status flipped `Proposed` → `Accepted`. Only Step 4b (dev `cloud-run-source-deploy` Artifact Registry repo) remains deferred, auto-provisioning on first `gcloud run jobs deploy --source` to dev. |
| 2026-12-16 | **D2 closed retroactively.** Scaffold + CI job have been live since 2026-12-03 (Session 10, PR #61) and the `ci/dbt-build-dev` job has been green on every PR since. Tracker was stale; flipped `[ ]` → `[x]` after verifying on PR #166 (29s, green). No new code — the D2 work was done when dbt's hello-world first auto-created `osp_analytics_dev` bare (which ADR 0008 Step 7 later imported into Terraform state). |
