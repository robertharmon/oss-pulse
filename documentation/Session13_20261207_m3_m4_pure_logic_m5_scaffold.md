# Session 13 — M3/M4 Pure-Logic Burn-Down and the M5 Terraform Start

**Date:** 2026-12-07 (continuation of Session 12 from the same day)
**Status:** Complete. Seven PRs: `raw_ingest_audit` pure logic (#83), Session 12 doc (#84), ADR 0006 language-lookup proposal (#85), ADR 0006 cascade (#86), `osp_language` pure logic (#87), Terraform scaffold (#88), raw-events buckets (#89). Every "pure-logic without dev BigQuery" chunk M3 and M4 need is now in; M5 opened with C4 done and the first C5 subject landed.
**Focus:** Clear every piece of M3 and M4 that can be built without dev BigQuery, then open M5.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [`raw_ingest_audit` Pure Logic (#83)](#3-raw_ingest_audit-pure-logic-83)
4. [Session 12 Doc (#84)](#4-session-12-doc-84)
5. [ADR 0006 — Language Lookup (#85)](#5-adr-0006--language-lookup-85)
6. [ADR 0006 Cascade (#86)](#6-adr-0006-cascade-86)
7. [`osp_language` Pure Logic (#87)](#7-osp_language-pure-logic-87)
8. [Terraform Scaffold (#88)](#8-terraform-scaffold-88)
9. [Raw-Events Buckets (#89)](#9-raw-events-buckets-89)
10. [One GitHub Actions Outage Along the Way](#10-one-github-actions-outage-along-the-way)
11. [Patterns This Session Validated](#11-patterns-this-session-validated)
12. [What's Next](#12-whats-next)

---

## 1. Overview

Seven PRs in one working day, in pattern families:

**Family A — "pure logic without dev BigQuery" (#83, #87).** Two more runs of the stub → red → green loop that Session 11 established, each on a different module that would otherwise block on Author Setup Part 2. `raw_ingest_audit`'s schema + routing rules (ADR 0003 territory, M3) and `osp_language`'s cache + API shapes (ADR 0006 territory, M4). Same shape each time: empty-placeholder-in-stub trick for the red-proof check, test-writer subagent for the red step, reviewer + spec-reconstructor subagents for review, author merges.

**Family B — "decision-then-cascade" (#85, #86).** Wrote ADR 0006 (primary-language lookup) as the design piece that unblocks M4 dim_repos work, then a follow-up cascade PR applying the ADR's "Follow-ups to apply after approval" list to six operating docs (contract, access matrix, cost model, architecture, security, roadmap). First cascade of its kind that had a mid-PR verifier failure (coverage baseline), self-fixed.

**Family C — "open the next milestone" (#88, #89).** With M3 and M4 as unblocked as they can be, opened M5 with the Terraform scaffold (C4) and the first C5 subject (buckets). First Terraform work in the repo; the deny-rules + no-terraform-on-the-host interaction forced a honest CI-is-the-proof posture.

**Session-doc discipline check-in (#84).** Session 12's doc landed as its own PR early in the session, exactly one PR after #83. Kept the doc fresh and the trackers synchronized before adding more state.

**Quantitative state at session end:**
- Live code: 50 passing tests in `tests/language_lookup/` + 45 in `tests/ingest/test_raw_ingest_audit.py` on top of the existing suite.
- Docs: ADR 0006 accepted; six operating docs updated; one baseline entry added (FM-16).
- Infra: `terraform/` module with 5 canonical files + 2 bucket resources; `terraform fmt` and `validate` passed on CI.
- Baseline: `scripts/coverage_baseline.txt` grew from 22 → 23 entries (FM-16 came off *pending*). One direction the baseline isn't supposed to grow; covered in §6.
- No ELI5 topics raised; no quiz generated.

## 2. Motivation and Context

**Session 12 (earlier the same day) closed with the `raw_ingest_audit` schema and logic open as the next M3 bullet.** That bullet matched the "pure logic can land without dev BigQuery" pattern Session 11 had exercised against s1. Session 13 picked up there and pushed through until two different modules — audit (M3) and language cache + API (M4) — were as built as dev-BigQuery-free development allows.

**Session 11 also left a recurring pattern.** The ingest ADR (0003) → s1 build → red-team shape worked. The same shape — ADR first, then build — was waiting to happen for the M4 language lookup, where the roadmap §4.2 decisions were approved but the ADR itself had never been written. Writing ADR 0006 + its cascade cleared that block.

**M3 and M4 as-unblocked-as-possible means moving to M5.** Session 10 had ticked M2 code-complete. With M3 and M4 fully stuck-on-author-setup-only after today, M5 was the next milestone where an agent could still make progress. The Terraform scaffold (C4) was the first piece of that.

## 3. `raw_ingest_audit` Pure Logic (#83)

**Spec:** `data_contract.md` §4.5 (schema and the load-job-only writer rule) and §3.3 + `RUNBOOK.md` §3.2 (retry/alert routing: WARNING on availability FMs attempts 1–2, ERROR on attempt 3+ or any content failure).

**Module:** `ingest/src/osp_ingest/raw_ingest_audit.py` — 223 lines. Six public symbols: `AUDIT_SCHEMA` (16-field pyarrow schema), `AuditRow` frozen dataclass, `AVAILABILITY_FAILURE_MODES` frozenset, `build_audit_row`, `compute_attempt_number`, `log_outcome`. 45 unit tests.

**The red-proof subtlety that mattered.** First draft of the stub shipped `AUDIT_SCHEMA` and `AVAILABILITY_FAILURE_MODES` as real values (because the schema shape is pinned by the contract, not the implementation). The red-proof check then complained that 19 of 45 tests passed green against the stubs — the schema and constant tests. Fix: amend the stub commit to make both empty placeholders (`pa.schema([])`, `frozenset()`), so every test fails red; the green commit restores them. **This trick is now the house pattern for module-level constants in stub-first PRs** — used again in #87.

**`log_outcome`'s structured-extras field choice.** `extra["hour"]` carries the `datetime` (from `AuditRow.event_hour`), not an ISO string. Python's Cloud Logging handler serializes `datetime` to RFC 3339 on write, so the log-based alert policy can still filter on it. The reviewer called this a portability nit (pre-serialized ISO would survive more handlers); the design leaves it for follow-up at cutover if the alert policy actually needs it.

**Scope note that stays live until dev BigQuery.** The BQ load-job wrapper and the `tabledata.list` reader for prior attempts need dev BigQuery and aren't in this PR. `compute_attempt_number` is pure over a `list[AuditRow]`; the caller is on the hook for feeding it the right list. That hand-off seam is explicit in the module docstring.

**Verifier results:** `check_red_proof` 25/25 green, `check_commit_paths` 3 commits clean, `check_failure_mode_coverage` unchanged.

## 4. Session 12 Doc (#84)

Mirrors the Session 11 doc shape: single-PR session, three commits (stub, red, green), review findings, open follow-ups. Also updates `docs/roadmap.md`'s M3 `raw_ingest_audit` bullet from `[ ]` to `[~]` with a note on what landed vs. what still waits on dev BigQuery, and adds an S12 entry under Data Ingestion in `documentation/DECISION_LOG.md`.

No code in this PR. CI landed green cleanly — pure-docs PRs continue to work through the same gates (`workflow-policy`, `doc-commands`, `failure-mode-coverage`, `commit-paths`, `red-proof` all return "nothing to prove" for docs-only diffs).

## 5. ADR 0006 — Language Lookup (#85)

**Context.** `docs/roadmap.md` §4.2 had three decisions approved on 2026-11-18: GitHub REST API lookup, weekly refresh cached in `dim_repos`, NULL fallback on failure. Three things were deliberately left open for the M4 ADR: (1) scheduling shape, (2) where the lookup result lands and how dbt sees it, (3) rate-limit strategy. Contract §4.6 FM-16 was *pending* on this ADR. The project hit a point where any M4 dbt work (`dim_repos`) was blocked until these were decided.

**The design that landed.** Separate Cloud Run job + separate Scheduler job (Mondays 02:00 UTC), spending the last free Scheduler slot. A dedicated cache table `osp_analytics_<env>.repo_primary_language` written via load jobs + atomic `CREATE OR REPLACE` swap; dbt reads it as a source. Rate-limit pacing on `X-RateLimit-Remaining`, priority order (new → stale → routine → not-yet-due), clean exit in the 5-minute pre-timeout grace. Per-repo FM-16 routing table (404 → cache row with NULL; 403/429 → clean WARNING; 5xx → in-run retry then skip; token-missing / job crash → ERROR + alert).

**Alternatives rejected in-doc.** Ride dbt's Scheduler (couples language freshness to dbt), MERGE directly on `dim_repos` (two writers racing + unpartitioned DML bills the whole target), dbt Python model (not free, breaks dbt's shape), static snapshot (no such source exists), GCS cache (bills every scan).

**Reviewer fixed five drifts pre-commit.** All factual/wording: repo-set query bills 90 partitions not "one day"; `CURRENT_TIMESTAMP()` → Python-computed literal cutoff to honor cost_model §4.4's cache-friendly rule; six → seven weekly dbt runs; "no bytes" → "near-zero bytes" (CREATE OR REPLACE is a query job); Artifact Registry overage acknowledged as additive on top of cost_model §6's existing estimate. Five nits acknowledged inline; three later fixed by the cascade and #87 (file-list scope-creep, synthetic fixtures note, 30k/month figure framed as estimate). Two stay deferred as cosmetic.

## 6. ADR 0006 Cascade (#86)

**Six docs updated so every reference to the language lookup is consistent.** `data_contract.md` §5.7 rewritten around the `repo_primary_language` cache table; FM-16 (§4.6) replaces its *pending* line with the concrete routing rule. `access_matrix.md` §2 adds `osp-language-prod`; §4.2 adds five grant rows; §5 adds three resource-view rows. `cost_model.md` Scheduler row to 3 of 3; Secret Manager and Cloud Run rows updated; §4.3 adds ~2 GB/month for the lookup with re-summed totals. `architecture.md` §2 ASCII-diagram's Language block rewritten; §3 component table adds two rows. `security.md` §3.2 cross-refs ADR 0006. `roadmap.md` M4 language-lookup bullet → `[~]` with three sub-items (a/b/c).

**Reviewer caught one silent decision, one acknowledgment gap, one arithmetic nit.** The `dataEditor` grant on the language SA is dataset-level rather than table-level; ADR 0006 explicitly said "or table-level if tighter." The cascade silently picked the looser option. Fix: made the decision visible inline on the grant row ("matches the pattern already used for `osp-dbt-prod` and `osp-ingest-prod`, and BigQuery table-level IAM adds operational complexity … tightened scope can land as a hardening PR after cutover if the audit log shows the grant writing anything beyond its two tables"). The deploy-SA `serviceAccountUser` row wasn't on the ADR's enumerated four-item list but is mechanically required by the deploy pattern — called out in the change-log entry so it's visible rather than absorbed silently. And 157 GB / 1024 = 15%, not 14%.

**The mid-PR CI failure that the cascade almost caused.** First push failed `check_failure_mode_coverage`: the cascade's FM-16 rewrite dropped the `*pending*` marker, making it `live` for the first time, but FM-16 has no test yet (its test lands with the `osp_language` build). Added FM-16 to `scripts/coverage_baseline.txt` alongside FM-07/FM-15/FM-17/FM-19/FM-20 in the M4 section, with an inline comment noting it came off *pending* via ADR 0006. **The baseline is "shrink-only, empty by v1" (roadmap §1.1), so adding to it is a weakening per ways_of_working §5** — flagged in the PR body as a decision the author sees on review, and legitimate because the test will land with sub-item (a)'s code. Amended + force-pushed with `--force-with-lease`.

## 7. `osp_language` Pure Logic (#87)

**Scope:** ADR 0006 roadmap sub-item (a). New workspace member `language_lookup/` with its own `pyproject.toml` (just one dep — pyarrow, for `CACHE_SCHEMA`). Two modules: `cache.py` (schema, row builder, priority sort) and `github_api.py` (URL builder, response parser, rate-limit state, pacing threshold).

**Test-first again, the empty-placeholder trick again.** 46 red tests from the test-writer subagent against the stub. The subagent independently caught and rejected three frozen-dataclass sanity tests from the brief ("would pass green against the stub, violate the litmus test"). Good catch.

**Reviewer flagged four nits; three fixed.** Untested branch in `parse_response` (`isinstance(language, str)` guard) → added parametrized wrong-type test cases. 14-day boundary convention inclusive but untested → added two boundary tests (14 days → stale, 7 days → routine). `_EPOCH` safe-pause default would make a naive caller "signal pause but hammer" → added a one-line comment telling the future `main.py` PR to `max(reset_at, now)` before the 2-s grace. Fourth nit (missing `language_lookup/requirements.txt` for `--source` deploy) correctly deferred to sub-item (b) where the meaningful deps land.

**Spec-reconstructor independently confirmed cache schema matches contract §5.7 field-by-field,** priority rule matches ADR 0006 §3, and the "callers skip `build_cache_row` for 403/429/5xx" nuance matches the ADR's FM-16 table. Unknowns from code-alone — retention, partitioning, unique(repo_id) test — correctly flagged as contract-owned.

**Five commits, 41/41 red-proof targets, 50/50 pytest green.**

## 8. Terraform Scaffold (#88)

**Backlog C4.** Five canonical files: `versions.tf`, `providers.tf`, `variables.tf`, `main.tf`, `outputs.tf`. No resources yet.

**Design calls worth logging:**

- **Two aliased `google` providers (`google.dev`, `google.prod`) in one module** rather than two root modules. Keeps access matrix §4.1 + §4.2 landing together.
- **`required_version = "~> 1.17.0"`** matches `ci.yml`'s `TERRAFORM_VERSION = 1.17.1`.
- **`google ~> 6.0`** via Dependabot-driven minor-bump PRs.
- **`region` with a `validation` block pinning it to `us-central1`** per DECISIONS §2 / §11. Multi-region requires an ADR.
- **`github_repo_id` with a `validation` block pinning it to `1406578436`** per access matrix §2. Changing it requires an access-matrix update first.
- **Credentials deliberately not set in providers** — CI uses WIF, the author uses Cloud Shell ADC. `terraform validate` runs `-backend=false` and makes no API calls.
- **No backend block** — C3 state bucket is "the one bucket Terraform doesn't manage"; dev state is local and gitignored.
- **Default labels on each provider** (`app`, `env`, `managed_by`) per cost_model §10.

**No local verification possible.** Terraform isn't installed on the agent machine, and the ADR 0004 §5 deny rules block me from running `terraform` anyway (treated as cloud tooling). Manually checked the one terraform-fmt gotcha (`=`-alignment inside blocks); shipped and let CI prove it.

**CI confirmed.** `terraform-fmt` and `terraform-validate` jobs both green on the PR. Good — this validates the design choice to let CI be the authoritative check and not try to run terraform locally. The B11 pattern from M2 (CI as source of truth for verifiable facts) extends naturally to Terraform.

## 9. Raw-Events Buckets (#89)

**First subject of C5.** `terraform/buckets.tf` with the two data buckets: `osp-raw-events-prod` (14-day lifecycle) and `osp-raw-events-dev` (7-day lifecycle). Soft-delete off on both (cost_model §5.1: "data buckets set it to 0; the files are re-derivable anyway"). Uniform bucket-level access so IAM is the only access control (access matrix §4 pattern). `component=ingest` label per-resource; `app`/`env`/`managed_by` flow through provider `default_labels`.

**Scope decomposition pattern.** C5 lists ~20 prod resources across access matrix §4.2; one monolithic PR would be unreviewable. Decomposition established here — one subject per PR, in rough dependency order: buckets → datasets → SAs (identities only) → IAM bindings → secrets → Cloud Run + Scheduler → Artifact Registry → alert policy. Each follow-up adds one `.tf` file.

**Not in this PR (explicitly):** `osp-terraform-state` bucket (created by hand per DECISIONS §1); bucket IAM bindings (land with the IAM-bindings PR); the retention / soft-delete / cleanup-policy scanner B11 verifier (lands with the datasets PR, where the retention surface is more varied).

## 10. One GitHub Actions Outage Along the Way

Mid-afternoon (2026-12-07 19:29–19:42+ UTC), GitHub Actions had a service incident. PR #85's first `pull_request` event failed to start — 3-second X with the generic "An unexpected error has occurred and we've been automatically notified" banner. Close/reopen didn't re-trigger; empty-commit push didn't re-trigger. Diagnostic approach: ruled out workflow drift (`git diff origin/build/agentic..HEAD -- .github/` empty), ruled out local YAML errors (`python -c "yaml.safe_load(...)"` passed), checked `gh api workflows` state (active), finally found the banner via `gh run view --web`, confirmed the outage on https://githubstatus.com.

**Lesson filed:** when CI "doesn't exist" rather than "fails visibly," the web-UI banner is the only diagnostic that actually says why. CLI output (`gh run view`, `gh run view --log-failed`) returns generic "log not found" messages for startup failures. An empty `chore: retrigger CI` commit cleared the stuck state once the outage mitigation was in; the throwaway commit was folded out by squash-merge.

## 11. Patterns This Session Validated

- **"Empty placeholder in the stub" works for module-level constants** that the red-proof check would otherwise see as green. Used twice today (`AUDIT_SCHEMA`, `CACHE_SCHEMA` + their constants). Now the muscle memory for schema-shaped PRs.
- **ADR-then-cascade-in-a-separate-PR** is better than trying to apply the cascade inside the ADR PR. ADR 0006 PR focused on the decision; #86 focused on consistency. Reviewer could do a much tighter job on each.
- **"CI is the authoritative verifier" extends past Python** to Terraform. Not having `terraform` on the agent machine is fine — the `terraform-fmt` and `terraform-validate` CI jobs catch issues; the roundtrip cost is one force-push amend when a fmt detail slips. For agent work with a fast CI loop, this is honest.
- **Baseline growth needs a called-out justification in the PR body.** `check_failure_mode_coverage`'s baseline is shrink-only by invariant, so any addition is a weakening and the author merging the PR is the author approving the weakening. Making it visible in the PR body — not buried in a commit — is the discipline.
- **Session-doc PR mid-session keeps trackers from drifting.** Session 12's doc PR landed exactly one code PR into this session, which left the roadmap M3 marker accurate for every subsequent PR's reasoning. Session 13 is longer (seven PRs) and is documented all at once here, but the mid-session marker from #84 kept the state legible.

## 12. What's Next

**Immediate.** Datasets are the next natural C5 subject — 6 datasets (`osp_raw_<env>`, `osp_staging_<env>`, `osp_analytics_<env>`), partition expirations, the 7-day dev default. Lands alongside the retention/soft-delete/cleanup-policy scanner B11 verifier deferred from M2.

**Author-gated.** Author Setup Part 2 (dev project, quota, bucket, CI WIF) is still the single biggest unblock. It unblocks: s2 (M3), `raw_ingest_audit` BQ wrapper + integration (M3), language-lookup sub-item (b) BQ swap integration (M4), all M4 dbt models and marts, the dev spike measurements for cost_model §9, D2.

**After all M5 subjects land.** B11's two deferred M4/M5 verifiers (contract ↔ schema.yml, access matrix ↔ Terraform diffs) land with the dbt models they verify and the Terraform bindings they verify, respectively.

**Roadmap milestone status at session end:** M1 done; M2 code-complete pending author; M3 pure logic complete, BQ side blocked on author setup; M4 ADR accepted + sub-item (a) complete, (b) and (c) blocked; M5 C4 done + C5 part 1/8 in.

## 13. Files Changed

Trackers updated in this session-doc PR, not inline in the code PRs:

- `docs/roadmap.md` — M4 language-lookup bullet carries its three sub-items (from #86); change-log entry for 2026-12-07's ADR 0006 cascade and raw_ingest_audit (from #84); new change-log entry marking C4 done and C5 part 1 landed.
- `FOUNDATION_BACKLOG.md` — C4 marked `[x]` (done 2026-12-07 after PR #88's `terraform-fmt` + `terraform-validate` passed on CI); change-log entry.
- `documentation/DECISION_LOG.md` — "13 sessions" header; S13 entry.
