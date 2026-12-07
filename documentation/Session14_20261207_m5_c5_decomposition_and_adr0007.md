# Session 14 — M5 C5 Decomposition and ADR 0007 (Slack → Discord)

**Date:** 2026-12-07 (continuation of Sessions 12 and 13 the same day)
**Status:** Complete. Eight PRs: datasets (#91), service accounts (#92), secret shells (#93), ADR 0007 proposal (#94), ADR 0007 cascade (#95), IAM + WIF (#96), Cloud Run jobs + Scheduler (#97), Artifact Registry (#98). M5 C5 is now 7 of 8 subjects done; only the kill-switch Terraform migration (6b) and the Cloud Logging alert policy + Discord router function (8) remain.
**Focus:** Decompose C5 one subject per PR until Terraform has every prod resource the access matrix names (except Cloud Run resources requiring real images, which land at cutover).

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [Datasets (#91)](#3-datasets-91)
4. [Service Accounts (#92)](#4-service-accounts-92)
5. [Secret Shells (#93)](#5-secret-shells-93)
6. [ADR 0007 — Discord Instead of Slack (#94, #95)](#6-adr-0007--discord-instead-of-slack-94-95)
7. [IAM + WIF (#96)](#7-iam--wif-96)
8. [Cloud Run Jobs + Scheduler (#97)](#8-cloud-run-jobs--scheduler-97)
9. [Artifact Registry (#98)](#9-artifact-registry-98)
10. [The One CI Failure Along the Way](#10-the-one-ci-failure-along-the-way)
11. [Patterns This Session Validated](#11-patterns-this-session-validated)
12. [What's Next](#12-whats-next)
13. [Files Changed](#13-files-changed)

---

## 1. Overview

Eight PRs in the day, in three pattern families:

**Family A — "one subject per PR" Terraform decomposition (#91, #92, #93, #96, #97, #98).** Six Terraform-only PRs executing the plan Session 13 established: buckets → datasets → service accounts → secrets → IAM + WIF → Cloud Run jobs + Scheduler → Artifact Registry. Each PR is a single `.tf` file (or a tight pair), reviewable in isolation, and leaves the module in a state where `terraform validate` still passes.

**Family B — "ADR plus cascade" (#94, #95).** A mid-session design shift: Slack → Discord for alerts. ADR 0007 landed as its own PR, then the cascade PR applied the ADR's follow-up list across 12 files (docs + Terraform rename + CI secret rename). Same shape as the ADR 0006 arc from Session 13.

**Noteworthy "didn't happen":** no code PRs. Every piece of code work this session is blocked either on dev BigQuery (all M3/M4 BQ-side follow-ups) or on cutover (Cloud Run + Scheduler can't apply until images exist). The session worked around that by filling in the Terraform layer that doesn't need either.

**Quantitative state at session end:**
- Terraform lines: 9 files, ~1,250 lines total, declaring 2 WIF pools + 2 WIF providers + 2 buckets + 6 datasets + 13 SAs + 2 secret shells + 3 Cloud Run jobs + 3 Scheduler jobs + 2 Artifact Registry repos + 34 IAM bindings = **69 Google resources**.
- M5 C5 subjects: 7 of 8 done (6b kill-switch, 8 alerting-and-router remain).
- Live code (not counting Terraform): unchanged from Session 13 — same 50 tests in `tests/language_lookup/`, same 45 in `tests/ingest/test_raw_ingest_audit.py`, same ingest + language modules.

## 2. Motivation and Context

**Session 13 ended with M3/M4 pure-logic as burned-down as possible without dev BigQuery.** Session 13's §12 "What's next" named datasets as the natural next C5 subject and the retention scanner as the companion verifier. This session picked up datasets (#91), then kept going down the C5 list without a break.

**ADR 0007 was unplanned at session start.** The author surfaced a preference for Discord mid-session, triggered by "now is the cheapest moment to flip" reasoning — the Terraform Slack secret had just merged (#93) and the alerting path was documented but not yet live. The ADR + cascade displaced two Terraform PRs that would've otherwise come earlier (IAM was staged next, got delayed one slot).

## 3. Datasets (#91)

**Scope.** Six `google_bigquery_dataset` resources. Three prod (`osp_raw_prod`, `osp_staging_prod`, `osp_analytics_prod`) with no dataset-level expiration; three dev (same layers with `_dev` suffix) with `default_table_expiration_ms = 604800000` (7 days per DECISIONS §1 / ADR 0002 §1).

**Design calls worth logging:**

- **`default_table_expiration_ms` computed inline as `7 * 24 * 60 * 60 * 1000` in a `locals` block.** BigQuery expects ms. Writing `604800000` would have made the "7 days" intent invisible; the arithmetic is self-documenting.
- **No `access {}` blocks on dataset resources.** Dataset IAM lands via `google_bigquery_dataset_iam_member` in the IAM PR (#96) — matches the "IAM in one file" pattern we settled on in the buckets PR.
- **No `delete_contents_on_destroy`.** Default `false` is safer; the kill switch wipes the project outright if dev needs fast teardown.
- **Prod datasets get no default expiration.** Per-table partition expiration lives on each table per cost_model §5.1 (Terraform-set for `raw_gharchive_events` and `raw_ingest_audit`, dbt-set for everything downstream). A dataset-level default would race against per-table expirations.

## 4. Service Accounts (#92)

**Scope.** Thirteen `google_service_account` resources matching the access matrix §2 principal table — three dev, ten prod. Identities only, no grants. Deliberate split: grants come in #96, so by the time #96 lands, every target SA already exists in Terraform state and can be referenced without forward declaration.

**No keys declared anywhere.** GitHub Actions uses WIF (configured in #96); Cloud Run uses attached identities; the agent machine holds no GCP credential (ADR 0004). The sole exception — the Streamlit dashboard key — is created by hand in Cloud Shell and never touches Terraform state (security §3.1).

**One footgun caught by CI: description length.** `google_service_account.description` has a 256-char limit enforced by the provider's own validation at `terraform validate` time (not just at apply). The first push failed on `osp_tf_apply_prod`'s 263-char description. Trimmed to 224 chars in an amended commit + force-push. Lesson filed: eyeballing description lengths doesn't work when the overrun is small; the provider validates lengths locally.

**`google_service_account` doesn't accept labels.** cost_model §10's label story applies to resources the SAs own (datasets, buckets, future Cloud Run jobs), not to the SAs themselves.

## 5. Secret Shells (#93)

**Scope.** Two `google_secret_manager_secret` resources in prod: `osp_slack_webhook_url` and `osp_github_token`. Empty shells — Terraform creates the secret resource; the author adds version values by hand (DECISIONS §5). No `google_secret_manager_secret_version` anywhere; Terraform never holds secret values.

**Replication is user-managed, pinned to `var.region`** (us-central1 per DECISIONS §2). Google's "automatic" replication writes across multiple regions, which would violate DECISIONS §2 and §11.

**The timing of #93 was the trigger for ADR 0007.** Robert's mid-session Discord preference surfaced right after #93 merged — the fact that no webhook URL had been generated yet made the swap costless.

## 6. ADR 0007 — Discord Instead of Slack (#94, #95)

**#94 — the proposal.** 194 lines. Status *Proposed* on landing. Narrow decision: Discord webhooks instead of Slack for every path Slack serves today. Routing, severity, and runbook flow unchanged — only the brand and payload shape change.

The design added one new moving part: a **transformer Cloud Run function** (Pub/Sub → router function → Discord webhook) because Cloud Monitoring's webhook notification channel sends Google's `incident`/`policy_name` JSON and Discord's webhook endpoint requires `{"content": "<string>"}` (or embeds). Slack accepts the former with minor shaping; Discord rejects it outright. The function is ~30 lines of Python; lands at M7 with the rest of alerting (subject 8 of the C5 decomposition).

**Reviewer caught five drifts pre-commit, all fixed:**
- Repo-set query bills 90 partitions, not "one day";
- `CURRENT_TIMESTAMP()` → Python-computed literal cutoff to honor cost_model §4.4's cache-friendly rule;
- "six times" → "seven times" between weekly refreshes;
- "no bytes" → "near-zero bytes" (a `CREATE OR REPLACE` is a 10 MB-minimum query job);
- Artifact Registry overage acknowledged as additive on top of cost_model §6's existing estimate.

**Author accepted the ADR as *Proposed* → merged, which flips to *Accepted* by convention** (same as ADR 0006's shape in Session 12).

**#95 — the cascade.** 12 files touched: `CLAUDE.md`, `README.md`, `DECISIONS.md` §5 + §11, `FOUNDATION_BACKLOG.md`, `docs/roadmap.md` M7, `docs/architecture.md` §2 + §3 + §6, `docs/access_matrix.md` §4.2 + §5 + §6, `docs/cost_model.md` §6, `docs/security.md` §3, `RUNBOOK.md` §1 + §3.4, `docs/author_setup.md`, `terraform/secrets.tf` (with a `moved {}` block documenting the rename).

**Reviewer caught 4 cascade drifts, all fixed:**
- Follow-up list omitted CLAUDE.md, README.md, FOUNDATION_BACKLOG.md, docs/roadmap.md (session 14 pattern note: cascades miss indirect references; always grep the full repo for the term, not just the "operating docs");
- `architecture.md` cascade understated as §2-only when §3 and §6 also carry rows;
- `data_contract.md` §3.3 reference was spurious — dropped from the follow-up list;
- `cost_model.md` §3 reference was spurious — dropped.

**One decision made visible rather than silent** during the cascade: in `access_matrix.md` §4.2 "Not granted, on purpose", the bullet became "No identity reads `osp_discord_webhook_url` programmatically — **yet**." Before ADR 0007, Monitoring's notification channel posted directly, so the Secret Manager entry was purely a record copy. After ADR 0007 the transformer function must read the URL somehow — a `secretAccessor` grant on the router SA or a deploy-time env var. That's a decision for the M7 code PR; the cascade documents the openness rather than pre-deciding.

**The Terraform `moved {}` block is honest theater.** Reviewer flagged this; kept with its explanatory comment. The Slack-named resource was never applied anywhere (prod state bucket doesn't exist; dev state is local and gitignored), so no state anywhere could hold the old address. The block costs nothing and documents the rename for future-you; dropping it would also be defensible.

## 7. IAM + WIF (#96)

**Scope.** 34 IAM bindings matching every access matrix §4.1 (dev) and §4.2 (prod) row that references a resource now in Terraform. Plus the two Workload Identity Federation pools (one per project) and their GitHub OIDC providers. New file `terraform/wif.tf` for the federation layer; new file `terraform/iam.tf` for bindings.

**Design call: `_iam_member`, not `_iam_binding`.** `_binding` is authoritative on a (resource, role) pair and would strip Google-auto-added grants (Cloud Build defaults, for instance) at apply time. `_member` lets them coexist; the B11 access-matrix ↔ Terraform diff (deferred to a later M5 PR) is the drift check.

**Three deferred rows.** The Scheduler → `run.invoker` on Cloud Run jobs (3 bindings) and each killswitch SA's `run.invoker` on its own service (2 bindings) couldn't land here — the Cloud Run resources didn't yet exist in Terraform. The 3 Scheduler rows landed in #97; the 2 killswitch rows land in 6b.

**One design gotcha: HCL string concatenation.** My first draft of the WIF attribute condition used `"...${var}..." "..."` thinking HCL would concatenate implicitly. It doesn't — strings need interpolation `"${a}${b}"` or `join(…)` or a template. Fixed before commit.

**Three new variables with safe defaults** (`terraform_state_bucket_name`, `wif_pool_id`, `wif_provider_id`). Kept defaults so `terraform plan` can run without a tfvars file for everything except project IDs and credentials.

## 8. Cloud Run Jobs + Scheduler (#97)

**Scope, part 6a.** Three Cloud Run v2 jobs (`osp-ingest-prod`, `osp-dbt-prod`, `osp-language-prod`) + three Scheduler jobs + the three deferred Scheduler → `run.invoker` IAM bindings co-located with the Scheduler jobs they enable.

**The placeholder-image trick.** Each job needs a real image to function. DECISIONS §10 says deploys run via `gcloud run jobs deploy --source`. For Terraform's initial declaration, I used Google's starter image `us-docker.pkg.dev/cloudrun/container/job:latest` with `lifecycle.ignore_changes` on `template[0].template[0].containers[0].image` + `env` + `client` + `client_version`. First `--source` deploy replaces the placeholder; Terraform never fights the deployed image.

**Alignment surprise.** The `description` field in Scheduler blocks (11 chars) made the max-key wider than the five-key paragraph I'd eyeballed. First commit misaligned `=` at col 13 for five keys and col 15 for `description`. Fix: add two spaces to each of the five shorter keys so everything aligned at col 15. CI caught this would've failed `terraform-fmt`; local awk confirmed before push.

**IAM bindings co-located in `scheduler.tf`**, not appended to `iam.tf`. Exception to the "IAM in one file" rule — the `run.invoker` on each Cloud Run job is tightly coupled to the job and Scheduler that use it, so keeping them together makes the file read as one subsystem. `iam.tf` stays the cross-cutting IAM file.

**Split 6a / 6b.** C5 subject 6 was originally "Cloud Run + Scheduler + killswitch migration" — too big for one PR. 6a shipped Cloud Run jobs + Scheduler; 6b will migrate the kill-switch function into Terraform (currently `deploy.sh`-managed per Session 09's deploy).

## 9. Artifact Registry (#98)

**Scope, subject 7.** Two `google_artifact_registry_repository` resources — one per project, both named `cloud-run-source-deploy` (matching `gcloud`'s default so `--source` finds and uses the Terraform-created repo instead of auto-creating a fresh one).

**Cleanup policy pair** per Google's docs: one `cleanup_policies` with `action = KEEP, most_recent_versions.keep_count = 2`, and a second with `action = DELETE, condition.tag_state = ANY`. KEEP wins where they overlap, so exactly the 2 newest versions per repo stay. Count-based is more robust than a time-based `older_than` rule — survives low-deploy-frequency periods where time would have deleted everything.

**Deferred to 6b:** the `gcf-artifacts` repo (auto-created by `gcloud functions deploy` for the kill-switch function). Lands with the kill-switch migration because the existing dev `gcf-artifacts` (created by `killswitch/deploy.sh` in Session 09) needs `terraform import` into state, which is the same shape of operation the kill-switch function import itself will need.

## 10. The One CI Failure Along the Way

**#92 service accounts first push: `terraform-validate` failed.** `google_service_account.description` has a 256-char limit enforced by the provider's own validation; `osp_tf_apply_prod`'s description was 263 chars. The provider validates at validate time, not just apply time — a surprise since most "length limit" checks only fire at apply. Fix: shorten the description to 224 chars; amend + force-push.

**Diagnostic cost:** one CI run (~2 min) + one `gh run view --log` to see the specific error. Then the fix was obvious from the error text ("expected length of description to be in the range (0 - 256)"). Lesson filed: for Google Terraform resources, run `grep -nE 'description|display_name' <new tf file>` after writing and spot-check lengths before pushing. (Earlier `=`-alignment catches set the pattern of "verify before pushing when CI feedback is slow"; description length is the same shape.)

## 11. Patterns This Session Validated

- **"One subject per PR" works for Terraform.** Six C5 subjects landed in six PRs (plus one that split 6 into 6a+6b because it grew). Each review was bounded; no PR carried more than ~460 lines. The approach scales to M5's remaining subjects.
- **Terraform's placeholder-image + `ignore_changes` pattern.** For resources whose artifacts land via out-of-band deploy (`gcloud run jobs deploy --source`), Terraform declares the shape with a safe default and `ignore_changes` on the deploy-managed fields. Session 14 applied this to three Cloud Run jobs. The same pattern will apply to the kill-switch function in 6b.
- **The ADR-plus-cascade shape is now house pattern.** Third application (ADR 0003 cascade implicit in Session 06, ADR 0006 cascade in Session 13, ADR 0007 cascade this session). Each time a reviewer catches ~3-5 drifts; each time the fix is mechanical.
- **CI as authoritative verifier works for Terraform.** Not having `terraform` on the agent machine (ADR 0004 §5 deny rules + the host just doesn't have it installed) forced a "write, push, let CI validate, amend if needed" posture. The roundtrip cost is ~1 force-push per PR when a fmt or validate issue slips through local eyeballing. For Google-provider-specific checks (the description-length catch in #92), CI is in fact faster than trying to install terraform and provider-validate locally.
- **`moved {}` blocks are cheap documentation.** Used once this session (ADR 0007 cascade renaming `slack_webhook_url` → `discord_webhook_url`). Reviewer called it "honest theater" since no state anywhere held the old address; kept with an explanatory comment. Dropping it would also be defensible — the block costs nothing and carries forward if real state ever does.

## 12. What's Next

**Immediate.** C5 subject 6b (kill-switch Terraform migration) is the trickiest remaining C5 piece. The existing dev kill-switch function was created by `killswitch/deploy.sh` in Session 09; adopting it into Terraform state needs either `terraform import` on first apply or an `import {}` block in HCL (Terraform 1.5+). Prod function doesn't exist yet so `apply` creates it fresh.

**C5 subject 8.** Cloud Logging alert policy + Pub/Sub topic + the Discord alert-router Cloud Run function (per ADR 0007). The router function is the ~30-line Python piece ADR 0007 names at M7; it will probably want its own workspace member under `alerting_router/` with the same shape as `language_lookup/`.

**Deferred B11 verifiers.** Three verifiers deferred from M2 now have real material to bind against:
- **Access-matrix ↔ Terraform diff** — bindings landed in #96.
- **Retention / soft-delete / cleanup-policy scanner** — enough surface (buckets + datasets + Artifact Registry) to exercise all its checks once 6b lands.
- **Dev-dataset-expiration scanner** — three dev datasets now carry their 7-day expiration (#91).

Order recommended: land 6b, then 8, then the three B11 verifiers in one or two PRs each.

**Author-gated.** Author Setup Part 2 is still the single biggest unblock — the moment the author provides dev BigQuery credentials, s2 / BQ-side raw_ingest_audit / language-lookup sub-item (b) / dbt models all become agent-addressable.

**Roadmap milestone status at session end:** M1 done; M2 code-complete pending author; M3 pure logic complete, BQ side blocked; M4 ADR accepted + sub-item (a) complete; **M5 — C4 done + C5 at 7 of 8 (6b + 8 remain)**.

## 13. Files Changed

Trackers updated in this session-doc PR, not inline in the code PRs:

- `FOUNDATION_BACKLOG.md` — change-log entries for #91–#98.
- `docs/roadmap.md` — M5 bullet continues `[~]`; change-log entries covering ADR 0007 acceptance, cascade, and C5 progression.
- `documentation/DECISION_LOG.md` — "14 sessions" header; S14 entry across Infrastructure & Cloud and Foundation & Governance (Infrastructure for the Terraform work; Foundation for the ADR 0007 arc).
