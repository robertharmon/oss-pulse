# Session 33 — Terraform Test Scaffolding And Coverage

**Date:** 2026-12-18
**Status:** Complete
**Focus:** Close the M5 `terraform test` gap. Scaffold the mechanism (test file + CI job), then extend coverage by subject across five PRs — buckets/datasets, scheduler, raw tables, Artifact Registry, Workload Identity Federation. Along the way surface a latent S32 bug, codify the mock_provider recipe for google resources, and record a user preference.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [PR Sequence](#3-pr-sequence)
4. [The `mock_provider` recipe](#4-the-mock_provider-recipe)
5. [Latent bug caught from S32 PR #200](#5-latent-bug-caught-from-s32-pr-200)
6. [Memory added](#6-memory-added)
7. [Learnings](#7-learnings)
8. [Files Changed](#8-files-changed)

---

## 1. Overview

Session 33 closed M5's `terraform test` gap in five merged PRs (#203–#207). The first PR scaffolded the mechanism — one test file, one CI job, one roadmap flip — and incidentally fixed a latent bug in S32 PR #200's dbt state-selector wiring that had been invisible until cache finally hit on a merge PR. The next four PRs extended coverage subject by subject: Cloud Scheduler jobs + run.invoker bindings (6 runs / 24 asserts), raw BigQuery tables (7 / 17), Artifact Registry cleanup policies (7 / 30), Workload Identity Federation (6 / 12). Final total: **31 runs / 77 asserts across five `*.tftest.hcl` files**, all offline via `mock_provider` (no credentials, no cloud, no BQ cost). The session also codified the mock_provider recipe for google resources — when `command = plan` works, when `command = apply` is needed, what to pin on `mock_resource` — and recorded a durable user preference: Robert has no terraform CLI locally and won't install one, so all terraform commands go through CI.

## 2. Motivation and Context

### Problem

Roadmap M5 bullets C3-C5 and C6 had `[~]` tails specifically on `terraform test`: *"none authored yet; done-criterion lowered to fmt + validate passing in CI."* fmt and validate were live since S10, but `terraform test` had never been scaffolded. The deferral was fine while the module was small; at 18 `.tf` files and ~69 resources, a single-line misconfig (flip `cleanup_policy_dry_run` to true, drop the `pull_request_target` ban from the WIF attribute_condition, lose `deletion_protection` on a prod table) could land unreviewed because fmt and validate don't check semantics.

### Approach

Three posture decisions:

1. **Mocked, offline, zero-cost.** `terraform test` runs in CI's existing `ci.yml` under a new `terraform-test` job. `mock_provider` blocks replace the real `google` providers, so no credentials, no API calls, no BQ cost. Same shape as the `terraform-validate` job next to it.
2. **Scaffolding first, coverage second.** PR #203 lands the first `.tftest.hcl` and the CI job together. Follow-ups extend coverage per subject.
3. **Invariants from already-locked specs.** Every assert cites DECISIONS, cost_model, access_matrix or an ADR. No invariants invented in the test file — if a drift would be a spec violation, assert it; otherwise don't.

### Prior Art

- **Session 10 (PRs ~#30–#40):** landed Terraform scaffold + `terraform fmt`/`validate` in `ci.yml`. The baseline this session extends.
- **Sessions 13–14 (PRs #88–#98):** the eight C5 subjects (buckets, datasets, service accounts, secrets, IAM, Cloud Run, Scheduler, Artifact Registry) landed one-per-PR. These are the resources this session asserts invariants about.
- **Session 20 (PRs #140–#143):** added `google_bigquery_table.raw_gharchive_events` + `raw_ingest_audit` for both envs. Tested in PR #205.
- **Session 31 (PR #192):** the roadmap audit that flipped 15 markers and reclassified M5 C3-C5 / C6 to `[~]` with an inline note that "`terraform test` under `terraform/tests/` not yet authored." This session closed that specific tail.
- **Session 32 (PR #200):** added dbt state-selector scoping to `ci-dbt.yml`. This session caught and fixed a latent path bug in that wiring — details in §5.

## 3. PR Sequence

### PR #203 — Scaffolding + CI job (`feat/terraform-test-scaffolding`)

**Shape:**
- `terraform/tests/basic.tftest.hcl` — 5 runs / 12 asserts over the simplest invariants: dev dataset 7-day `default_table_expiration_ms`, prod datasets no dataset-level expiration, raw buckets UBLA, raw buckets soft-delete off, raw buckets lifecycle ages (14d prod / 7d dev).
- `.github/workflows/ci.yml` — new `terraform-test` job: `terraform init -backend=false` then `terraform test`. Zero credentials, zero cloud, skips cleanly on no test files.
- `docs/roadmap.md` — M5 C3-C5 and C6 inline notes updated to reflect scaffolding landed.

**Three Terraform-behavior unknowns surfaced, handled in two amendments:**

1. **`condition` inside `lifecycle_rule` is a set, not a list.** `[0]` indexing was rejected: *"Block type condition is represented by a set of objects, and set elements do not have addressable keys."* Fixed by wrapping with `one()`, which unwraps the single set element and errors loudly if a future PR ever adds a second condition — itself a drift signal worth catching.

2. **Prod `default_table_expiration_ms` plan-time shape.** Written defensively as `== null || == 0`; passed on first run, no fix needed.

3. **`google_project.number` as string vs int in `mock_data`.** Set as string, passed.

**Incidental fix:** on this same PR branch, `ci-dbt / dbt-pr-check` failed with `Got a state selector method, but no comparison manifest` — see §5.

**Final state:** 5 runs / 12 asserts. Status flips: M5 C3-C5 note mentions the scaffolding; M5 C6 flips `terraform test not yet landed` to landed.

### PR #204 — Scheduler (`feat/terraform-test-scheduler`)

**Scope:** three `google_cloud_scheduler_job` resources (ingest hourly, dbt daily, language weekly) + three `google_cloud_run_v2_job_iam_member` run.invoker bindings.

**Invariants:**
1. `retry_count = 0` on every job (ADR 0003 §1 — Scheduler retry would create concurrent executions).
2. `time_zone = "Etc/UTC"` (DECISIONS §2).
3. `paused = true` (cutover runbook).
4. Schedule cadences match locked values (`"15 * * * *"`, `"30 1 * * *"`, `"0 2 * * 1"`).
5. OAuth SA on every job resolves to `osp_scheduler_prod`.
6. Each run.invoker binding has `roles/run.invoker`, right member, right target.

**Three rounds of iteration before green:**

- **Round 1:** Invariants 5-6 fail with "Unknown condition value — one of the values your condition depended on is not known until after the plan has been applied." Both sides of the equality interpolate `google_service_account.osp_scheduler_prod.email`, which `mock_provider` leaves as "known after apply."

  Fix: add `mock_resource "google_service_account"` to the prod `mock_provider` pinning `.email` to a literal. Compare both sides of Inv 5/6 to the literal string instead of the symbolic reference.

- **Round 2:** Only the LHS (`scheduler_job.http_target.oauth_token.service_account_email`) still unknown. The scheduler_job references `osp_scheduler_prod.email` but under `command = plan` + mock_provider, values don't propagate through the resource dependency graph.

  Fix: switch Invariants 5-6 to `command = apply`. Mocked apply stays offline (mock_provider fakes every API call at apply time too) but resolves values through the dep graph. Invariants 1-4 stay on `command = plan`.

- **Round 3:** `command = apply` surfaces a new failure — the google provider validates `service_account_id` references in iam.tf against a regex. `mock_resource "google_service_account"` pinned only `.email`, leaving `.name` auto-mocked to random 8-char strings (`"ouvcuidf"`, `"imf7llzv"`) that fail the regex.

  Fix: pin `.name` too in the universal `mock_resource` defaults, with a regex-valid `projects/<project>/serviceAccounts/<email>` value. Also add a matching universal mock to the dev `mock_provider` since iam.tf has dev SAs.

**Final state:** 6 runs / 24 asserts, all green.

### PR #205 — Raw tables (`feat/terraform-test-tables`)

**Scope:** four `google_bigquery_table` resources (`raw_gharchive_events` + `raw_ingest_audit`, two envs each).

**Invariants:** partition expiration = 3 days on `raw_gharchive_events` (contract §4.1), HOUR partitioning on `created_at`, clustering on `repo_id` (asserted via `clustering == tolist(["repo_id"])` — catches extra-column drift too), NO `time_partitioning` on `raw_ingest_audit` (stays small by design), `deletion_protection = true` on prod / `false` on dev, `component = "raw"` label on all four.

**Result:** 7 runs / 17 asserts, green on first run. All user-set attributes, no cross-resource deps, so lightest mock (`mock_data "google_project"` only) and `command = plan` throughout.

### PR #206 — Artifact Registry (`feat/terraform-test-artifact-registry`)

**Scope:** four `google_artifact_registry_repository` resources — `source-deploy` and `gcf-artifacts`, two envs each.

**Why this subject:** cost_model §6 estimates $0.02–0.20/month overage *with* the `keep-2-newest` policy in place; without it, image storage grows unbounded. If either repo's `repository_id` drifts from the `gcloud` default, `gcloud run jobs deploy --source` silently creates a second repo with no cleanup policy.

**Invariants:** repo IDs match gcloud defaults, DOCKER format, `cleanup_policy_dry_run = false`, KEEP policy with `keep_count = 2`, DELETE policy covers `tag_state = "ANY"`, exactly 2 `cleanup_policies` entries per repo, `component` labels (`"deploy"` / `"killswitch"`).

**New pattern — find nested-block entries by field, not by index:**

```hcl
condition = one([
  for p in google_artifact_registry_repository.source_deploy_prod.cleanup_policies :
  p if p.id == "keep-2-newest"
]).action == "KEEP"
```

Order-independent whether `cleanup_policies` surfaces as list or set under google v6. `one()` on the filtered list errors if 0 or >1 match — itself a drift signal.

**Result:** 7 runs / 30 asserts, green on first run.

### PR #207 — Workload Identity Federation (`feat/terraform-test-wif`)

**Scope:** two `google_iam_workload_identity_pool` + two `google_iam_workload_identity_pool_provider` resources.

**Why this subject:** WIF is the one gate between GitHub Actions and oss-pulse's GCP. The `attribute_condition` keeps *any other repo's* token out — if its `repository_id == '1406578436'` literal drifts or the `pull_request_target` ban falls off, the fence comes down silently.

**Invariants:** OIDC issuer URI == GitHub canonical, `attribute_condition` deep-equals the exact literal (anchored against the rendered string including `'1406578436'`), `attribute_mapping` deep-equals the 3-key map, pool/provider IDs match locked defaults, each provider wires to its own pool (prevents swapped bindings).

**One round of iteration:**

- **Round 1:** Invariant 3 (map deep-equality) failed with "LHS and RHS values are of different types." `attribute_mapping` is typed `map(string)` on the google schema; the HCL object literal `{ ... = "..." }` is `object(...)`. HCL's `==` treats these as different types even when keys and values match.

  Fix: wrap the RHS in `tomap({...})`. One line. Both asserts in Inv 3 updated.

**Result:** 6 runs / 12 asserts, green after the fix.

## 4. The `mock_provider` recipe

The pattern this session arrived at, for future `.tftest.hcl` files:

### Default: light mock + `command = plan`

Works when:
- All invariants read user-set (not computed) attributes
- No assert crosses a resource dependency edge (reference-form like `resource_a.x == resource_b.y` where either side is computed)

Shape:

```hcl
mock_provider "google" {
  alias = "prod"
  mock_data "google_project" {
    defaults = {
      number     = "222222222222"
      project_id = "oss-pulse-prod-test"
    }
  }
}
```

Three of the five files use this (`basic`, `tables`, `artifact_registry`, `wif`).

### Heavy mock + `command = apply` (when deps cross)

Required when an assert reads a value that only resolves through the resource dependency graph (e.g., `scheduler_job.http_target.oauth_token.service_account_email`, which config-references another resource's `.email`).

Add `mock_resource "google_service_account"` (or the relevant resource) to each provider, pinning every attribute that:
- Appears on the LHS or RHS of an assert, AND
- The google provider validates at apply time (e.g., `.name` with its `projects/<p>/serviceAccounts/<email>` regex)

Use `command = apply`. Mocked apply stays offline — `mock_provider` fakes every API call at apply time too — but resolves values through the dep graph.

**Scope note:** `mock_resource` applies to ALL resources of that type in the plan. Every `google_service_account` in `scheduler.tftest.hcl` returns the same email/name. Fine when no assert distinguishes between SAs. Future files that need per-SA distinction should use per-run `override_resource` blocks instead.

### Set-vs-list hedge for nested blocks

Nested blocks in google v6 can surface as either `list` or `set`. Set elements can't be indexed with `[0]`. The portable pattern is `one(...)`:

```hcl
# Works whether the block is set-shaped or list-shaped
condition = one(google_storage_bucket.raw_events_prod.lifecycle_rule[0].condition).age == 14
```

`one()` returns the single element, errors if 0 or >1 — the error-if-many case catches drift too.

For multi-entry nested blocks (`cleanup_policies` has two per repo), use a `for`-expression filter + `one()` so iteration order doesn't matter:

```hcl
condition = one([
  for p in r.cleanup_policies : p if p.id == "keep-2-newest"
]).action == "KEEP"
```

### Type coercion for map comparisons

Schema-typed `map(string)` attributes don't `==` against HCL object literals. Wrap the literal:

```hcl
condition = r.attribute_mapping == tomap({
  "google.subject" = "assertion.sub"
  ...
})
```

### Summary table

| Scenario | mock | command | nested access |
|---|---|---|---|
| User-set attrs, no cross-ref | `mock_data` only | `plan` | `one()` on single blocks; `for`-filter + `one()` on multi |
| Cross-resource ref or computed attr on RHS | `mock_resource` pinning every used attr (incl. `.name` if referenced by regex-validated fields elsewhere) | `apply` | same |
| Map equality | n/a | n/a | `tomap({...})` on RHS |

## 5. Latent bug caught from S32 PR #200

On the PR #203 branch (totally unrelated to dbt), `ci-dbt / dbt-pr-check` failed with:

```
Runtime Error
  Got a state selector method, but no comparison manifest
```

Even though the `actions/cache/restore` step succeeded (`Cache hit for restore-key: dbt-manifest-build/agentic-3487c11...`, 133 KB restored), and the bash file-check passed (`[ -f dbt-state/manifest.json ]` took the state-scoped branch, not the fallback).

**Root cause:** dbt-core resolves `--state` relative to `--project-dir`, not CWD. With `--project-dir dbt --state dbt-state`, dbt looked at `dbt/dbt-state/manifest.json` where nothing exists — it then silently dropped the state reference and errored when `state:modified+` had no comparison manifest.

**Why it was latent since S32:** every prior run either missed the cache (first run after PR #200 merged — no baseline yet) or hit it after fallback paths. PR #203 was the first PR where a cache saved from a successful merge-tier build (`dbt-manifest-build/agentic-3487c11...`) actually restored on a PR-tier run.

**Fix (folded into PR #203):** pin `--state` and the file-check to `$GITHUB_WORKSPACE/dbt-state` (absolute path). Applied in both `dbt-pr-check` and `dbt-build-dev` jobs. Save/restore path stays `dbt-state/` (actions/cache resolves relative to workspace root).

## 6. Memory added

**`no-terraform-locally.md`** — Robert has no terraform CLI installed locally and has decided not to install one. All terraform commands (`fmt`, `validate`, `test`, `plan`, `apply`, `init`) run through:

- GitHub Actions CI — the normal path. `terraform-fmt`, `terraform-validate`, `terraform-test` need no credentials.
- Author's GCP Cloud Shell — for the ADR 0008 flow (`init` producing the lock file, `plan`, `apply`, `import`, state ops against dev).

**How future sessions apply this:** never propose a local `terraform <cmd>` as a manual step in a PR handoff. Push the branch and let CI run it. For things CI can't exercise (live `plan`/`apply` against dev), route through Cloud Shell.

Indexed in `MEMORY.md`.

## 7. Learnings

1. **mock_provider has a learning curve.** The scheduler PR needed three rounds of iteration (plan-time unknowns → command=apply → regex validation). Each round was a specific lesson about how the mock machinery interacts with the google provider schema. Session 33's codified recipe in §4 should let future `.tftest.hcl` files hit green on first try for common cases.

2. **Latent CI bugs surface when pre-existing fallback paths stop firing.** The S32 state-selector bug sat undetected because every prior run took the "no baseline manifest" branch. First real cache hit exposed it immediately. Pattern: bugs behind fallbacks can lurk for weeks; the first time the happy path is actually taken is the real integration test.

3. **GHA has silent transient failures.** On PR #203, four different jobs failed with `Failed to connect to github.com port 443` from inside the runner's own checkout. No incident on status page. Retries cleared it. Not every red CI result is a code problem.

4. **Spec-anchored tests catch real risk.** The security-critical WIF `attribute_condition` test (Invariant 2 — anchored against the literal `'1406578436'`) is the kind of assert that stops a quiet change from unlocking GCP to arbitrary repos. Worth the whole PR by itself.

5. **"The terraform test will discover it on first CI run" is a valid handoff.** With no terraform locally and no author time to simulate, several test files landed with flagged ambiguities ("if this fails, fallback is X"). Every one that failed, failed exactly as predicted, and the fix was additive. The test-writer subagent's "Terraform-behavior ambiguities" reporting pattern made this reliable.

## 8. Files Changed

### Created

| File | Purpose |
|---|---|
| `terraform/tests/basic.tftest.hcl` | 5 runs / 12 asserts over bucket + dataset invariants (PR #203). |
| `terraform/tests/scheduler.tftest.hcl` | 6 runs / 24 asserts over scheduler jobs + run.invoker bindings (PR #204). |
| `terraform/tests/tables.tftest.hcl` | 7 runs / 17 asserts over raw BigQuery tables (PR #205). |
| `terraform/tests/artifact_registry.tftest.hcl` | 7 runs / 30 asserts over AR repos + cleanup policies (PR #206). |
| `terraform/tests/wif.tftest.hcl` | 6 runs / 12 asserts over WIF pools + providers (PR #207). |
| `~/.claude/projects/.../memory/no-terraform-locally.md` | User preference: no local terraform CLI; all terraform through CI or Cloud Shell. |

### Modified

| File | Change |
|---|---|
| `.github/workflows/ci.yml` | New `terraform-test` job: `init -backend=false` then `terraform test`. Zero credentials. Skips cleanly on no test files. |
| `.github/workflows/ci-dbt.yml` | Fixed latent S32 PR #200 bug — `--state` now `$GITHUB_WORKSPACE/dbt-state` (absolute), matches cache restore location. Both dbt-pr-check and dbt-build-dev jobs. |
| `docs/roadmap.md` | M5 C3-C5 note updated to cite scaffolding landed + follow-up subjects. C6 flipped `terraform test not yet landed` → landed, cross-refs the ci.yml job. Both bullets stay `[~]` (prod plan/apply still gate on cutover). |
| `~/.claude/projects/.../memory/MEMORY.md` | Indexed the new `no-terraform-locally` memory. |

### Running totals at session end

**5 `*.tftest.hcl` files, 31 runs, 77 asserts** — all offline via `mock_provider`, zero cost, zero credentials, same posture as `terraform-validate` next to it.

Remaining subjects for future sessions (bite-sized, one PR each): `iam.tf`, `cloud_run_jobs.tf`, `secrets.tf`, `alerting.tf`, `killswitch.tf`, `service_accounts.tf`.
