## Session 31 - Documentation Audit; CI Path-Filter; Cross-Session Tracker Rule

**Date:** 2026-12-18
**Status:** Complete - six PRs merged.
**Focus:** Session 30 closed the B11 M4 verifier trio, so M4 is substantively code-complete and the agent-side runway shortened. Session 31 started with "let's do M4 (b)" but discovered the roadmap claimed (b) was still open when it had been done four sessions ago. That triggered a systematic three-tier audit of every cross-session tracker and a procedural fix so this doesn't recur.

---

## Table of Contents

1. [Overview](#1-overview)
2. [PR #192 - roadmap audit (15 flips)](#2-pr-192--roadmap-audit-15-flips)
3. [PR #193 - Tier 1: FOUNDATION_BACKLOG + OPEN_LOOPS + CLAUDE.md](#3-pr-193--tier-1-foundation_backlog--open_loops--claudemd)
4. [PR #194 - CI path-filter for dbt jobs](#4-pr-194--ci-path-filter-for-dbt-jobs)
5. [PR #195 - cross-session tracker update rule in CLAUDE.md](#5-pr-195--cross-session-tracker-update-rule-in-claudemd)
6. [PR #196 - Tier 2: author_setup §2.3 + cost_model §9 + baseline M-01](#6-pr-196--tier-2-author_setup-23--cost_model-9--baseline-m-01)
7. [PR #197 - Tier 3: ADR 0006 + 0007 status flips](#7-pr-197--tier-3-adr-0006--0007-status-flips)
8. [Key learnings](#8-key-learnings)
9. [What agent-side work remains](#9-what-agent-side-work-remains)
10. [Session metrics](#10-session-metrics)

---

## 1. Overview

Session 30 closed the B11 M4 verifier trio and the roadmap looked near-complete on paper. Session 31 opened with Robert saying "let's do M4 (b)" - the language-lookup BQ-swap integration. On checking the actual code, (b) had been done across S23/S24/S25. The roadmap hadn't been updated.

That revealed a drift pattern: session docs were being written correctly each session, but the cross-session trackers (`docs/roadmap.md`, `FOUNDATION_BACKLOG.md`, `OPEN_LOOPS.md`) weren't being flipped in parallel. Over six sessions the roadmap accumulated 15 stale status markers. The fix had three parts:

1. **Audit every tracker** in three tiers (roadmap first, then backlog + OPEN_LOOPS + CLAUDE.md, then rest).
2. **Codify a rule** in CLAUDE.md that session-end means updating trackers too, not just writing the session doc.
3. **Fix the perverse incentive** that made docs PRs expensive: every PR was firing the dbt CI jobs (~2.4 GiB of BQ per docs PR cycle) for zero signal. Path-filter so docs changes don't touch dbt CI.

| PR | Scope | Status |
|---|---|---|
| **#192** | `docs/roadmap.md` - 15 status flips + change-log entry | Merged |
| **#193** | `FOUNDATION_BACKLOG.md` 7 flips + `OPEN_LOOPS.md` cleanup + `CLAUDE.md` "Not yet runnable" fix | Merged |
| **#194** | Split dbt CI jobs to `ci-dbt.yml` with docs path-ignore | Merged |
| **#195** | CLAUDE.md rule: at session end, update cross-session trackers | Merged |
| **#196** | Tier 2: `author_setup.md` §2.3 kill-switch gap + `cost_model.md` §9 item 2 + coverage_baseline M-01 comment | Merged |
| **#197** | Tier 3: ADRs 0006 + 0007 Proposed -> Accepted | Merged |

**Headline:** the full cross-session documentation layer is now accurate to the repo's state. Docs PRs now cost ~0 BQ. A codified rule prevents the drift pattern from recurring.

## 2. PR #192 - roadmap audit (15 flips)

Systematic status-marker audit against the merged work. Fifteen flips across M2, M4, M5, M6, M7.

**M2 (4):** Author setup Part 1 + Part 2 -> `[x]`, C9 kill switch -> `[x]`, B11 verifier tooling -> `[x]`, Dev spike -> `[x]`.
**M4 (7):** Staging/core/dim models -> `[x]` (S26/S27), language-lookup (a) -> `[x]` (S13), (b) -> `[x]` (S23/S24/S25), B11 verifiers -> `[x]` (S29/S30), four marts -> `[x]` (S27), reconciliation+metamorphic -> `[x]` (S28), red-team round -> `[x]` (S29).
**M5 (2 -> `[~]`):** C3-C5 and C6 CI - dev-side done, prod-apply + `terraform test` remain.
**M6 (1):** Dashboard app.py -> `[x]` (S15/S16).
**M7 (4):** Cutover runbook -> `[x]` (S16), docs polish -> `[x]` (S16), alerting -> `[~]`, final red-team round -> `[~]` (plan drafted S17, round runs at end-of-M7).

Each flip carries cross-refs to the session that landed the work. Change-log entry at the bottom summarizes the whole audit.

## 3. PR #193 - Tier 1: FOUNDATION_BACKLOG + OPEN_LOOPS + CLAUDE.md

Parallel-drift gap on `FOUNDATION_BACKLOG.md` + resolved items in `OPEN_LOOPS.md` + a stale CLAUDE.md line.

**FOUNDATION_BACKLOG.md (7 flips):** B11 verifier tooling -> `[x]`, C1 GCP projects -> `[~]` (dev done, prod waits), C2 BQ scan quota -> `[x]` (quota incidents prove enforcement), C5 Terraform foundation -> `[~]` (dev all 8 subjects landed), C6 Terraform CI -> `[~]`, C7 Secrets wired -> `[~]` (WIF live, secret shells declared), C9 kill switch -> `[x]`. Items stay `[~]` rather than `[x]` where the prod half completes at cutover.

**OPEN_LOOPS.md:** DELETED the `data_contract.md` §4.2 materialization-bullet drift item (closed by S29 PR #189, per the file's "delete when done" rule). ADDED two items from S29 structural learnings: (1) `dbt-build-dev` state-selector scoping for per-merge cost, (2) extend contract-schema diff to §5.1 + §5.2 via prose parser or markdown-table conversion.

**CLAUDE.md:** `## Running the pipeline` section no longer says "Not yet runnable - see Current phase." Dashboard code-complete S15/S16 means `streamlit run dashboard/app.py` works today against fixture CSVs. Section rewritten to describe that path and point at README's §Running locally.

**README.md:** NO changes. Status section already says "Code-complete; cutover pending," repo map accurate, Running locally correct. Good shape.

## 4. PR #194 - CI path-filter for dbt jobs

Split from `ci.yml` into a new workflow `ci-dbt.yml` with `paths-ignore` so docs-only PRs don't fire the three BQ-costing jobs (`dbt-pr-check`, `dbt-build-empty`, `dbt-build-dev`).

**Why:** Session 29's merge-velocity BQ-quota incident exposed that every PR was burning ~2.4 GiB of BQ per full lifecycle (`dbt-pr-check` ~600 MiB + `dbt-build-empty` ~90 MiB on PR-tier, then `dbt-build-dev` ~1.66 GiB on merge). For docs PRs that's zero-signal spend. A session with a handful of docs PRs could exhaust the 10 GiB daily budget before any real code change. The path-filter makes future docs PRs essentially free from a BQ perspective.

**Split:** `ci.yml` keeps every lint/typecheck/verifier/secret-scan job; `ci-dbt.yml` holds just the three dbt jobs with `paths-ignore` on `docs/**`, `documentation/**`, `**.md`, `LICENSE`, `.gitignore`. Job names stay the same so any future required-check-list reference works whether GitHub reports the check as `ci-dbt / dbt-pr-check` or `ci / dbt-pr-check`.

**Trade-off:** If a docs change implies a schema/mart drift (unlikely), the pre-merge dbt validation is skipped. Mitigation: `contract-schema-diff` verifier stays in `ci.yml` and fires on docs PRs, so column drift between `data_contract.md` and `schema.yml` is still caught without touching BQ.

Complementary long-term fix is the `dbt-build-dev` state-selector OPEN_LOOP — this path-filter handles PR-tier cost on docs PRs; state selectors would handle merge-tier cost on code PRs.

## 5. PR #195 - cross-session tracker update rule in CLAUDE.md

The procedural fix for the drift pattern. Added 21 lines to `CLAUDE.md`'s `## Project memory` section, extending the "At session end..." paragraph with an explicit rule:

- `docs/roadmap.md` - flip any status markers the session changed; add a change-log entry if structural.
- `FOUNDATION_BACKLOG.md` - same flips for A/B/C/D items.
- `OPEN_LOOPS.md` - DELETE items the session closed (per the file's own rule); ADD items the session surfaced.
- `QUESTIONS.md` - move resolved items from Open to Answered.

Points at the 2026-12-18 audit as the motivating lesson so future readers see why the rule exists.

## 6. PR #196 - Tier 2: author_setup §2.3 + cost_model §9 + baseline M-01

Three small targeted fixes in the second-priority docs.

**author_setup.md §2.3 kill switch:** Removed the stale "Known gap" workaround that described manual `serviceUsageConsumer` grant. Terraform now applies the four kill-switch SA grants via `terraform/iam.tf`; `killswitch/deploy.sh`'s header lists them as Terraform preconditions. The workaround is obsolete.

**cost_model.md §9 item 2:** Flipped from "Partial 2026-12-03" to done. S29/S30's full-DAG measurement confirmed the 10 MiB per-query floor applies to `LIMIT 0` empty-model queries: ~190 operations per `dbt build --empty` = ~1.9 GiB per run. That's what forced the S30 rescoping to `dbt run --empty` (~11 operations, ~90 MiB). Change-log entry added.

**scripts/coverage_baseline.txt:** M-01 comment flipped from "ships as a pytest integration test later" to reference the live test path and S28 PR #179.

## 7. PR #197 - Tier 3: ADR 0006 + 0007 status flips

Spot-check across the remaining docs (DECISIONS, CONVENTIONS, ways_of_working, access_matrix, docs/security, QUESTIONS, ADRs 0001-0005 + 0008). Found two ADRs stuck at "Proposed" while fully implemented.

**ADR 0006 (language-lookup):** Proposed 2026-12-07 (PR #85), cascade applied in PR #86, (a) landed S13 (PR #87), (b) + orchestrator landed S23 (PRs #153, #155) + S24 (PRs #156-#160), deferred features landed S25 (PR #162). Flipped to **Accepted** with sub-item status in the header.

**ADR 0007 (Discord):** Proposed 2026-12-07, cascade applied S14. `alerting_router/` package lives, `terraform/alerting.tf` declares the alert policy + router. Flipped to **Accepted**.

**Why the other Tier 3 docs weren't touched:** All spot-checked clean. ADR 0008 §127 contains "datasets NOT yet created" phrasing that's historically accurate at ADR creation time. ADRs are historical artifacts; bodies describe the state at decision time; subsequent evolution goes in the header `Status` line and the change log. ADR 0008's header already carries "dev-side §Implementation plan complete 2026-12-14" — that's the current-state signal; the body stays intact.

## 8. Key learnings

**(1) Documentation drift is a slow leak with a sharp cost.** The roadmap had accumulated 15 stale markers across six sessions. Session 31 started with "let's do M4 (b)" when (b) had been done four sessions ago — the agent read the stale doc, not the git log. A session's first 20 minutes went into reconciling what the doc claimed vs what the code actually shows. The structural fix (session-end tracker rule, PR #195) is cheaper than periodic audits.

**(2) CI cost is a correctness concern, not just an operational one.** The merge-velocity BQ-quota pattern (every PR fires ~2.4 GiB of dbt-related BQ) was already noted in S29's learnings as the "long-term fix is state-selector scoping." But the short-term fix — path-filter docs PRs — turned out to be a 5-line YAML change. S29 framed the problem correctly but the "long-term" framing deferred the cheaper fix. Worth remembering: sometimes the right next move isn't the biggest.

**(3) ADR status lines are their own drift surface.** Two ADRs stuck at "Proposed" while fully implemented. ADR status is a header line, not a body claim, which makes it easy to miss when applying the cascade. The new session-end rule doesn't explicitly cover ADR status flips, but the same discipline applies: if a session accepts/implements an ADR, update the Status line in the same session.

**(4) README was already accurate.** The one portfolio-facing doc was in good shape. That's a signal that maintenance attention was being paid where it mattered most; the inner docs got neglected because they're less visible. Something to guard against: the doc with the biggest audience sees the most upkeep; the docs the agent actually reads every session get least.

## 9. What agent-side work remains

Agent-side M-level bullets still `[ ]`:

1. **Language-lookup (c) Terraform** — rides with M5 Terraform.
2. **M6 query dry-runs in CI** — small PR, bounded.
3. **M7 deploy workflow** — `.github/workflows/deploy.yml` writing + wiring.

Agent-side `[~]` tails:

4. M5 `terraform test` under `terraform/tests/` — low risk at solo-author scale, but in-scope before cutover.
5. M7 alerting webhook smoke test via `ci-alerts`.
6. M7 final red-team round (end-of-M7, pre-cutover).

Author-side work (not agent-doable):

7. Three B11 M4 drill PRs + ruleset required-check additions.
8. Prod project creation + Environments (`prod-plan`, `prod-apply`, `prod-deploy`).
9. Cutover itself (one-shot, from `main`).

Session 32 could pick any agent-side item. Lean by cost/leverage: #2 (query dry-runs, small) or #4 (`terraform test`, bounded + closes a `[~]`).

## 10. Session metrics

- **PRs merged:** 6 (#192, #193, #194, #195, #196, #197).
- **Lines changed:** ~500 across docs (net of trimming stale blocks).
- **Production code changed:** 0 lines.
- **CI config changed:** `ci.yml` -118 lines (dbt jobs moved out), `ci-dbt.yml` +151 lines (new file). Net neutral.
- **BigQuery quota consumed:** small - most of today's cost came from the Session 30 merges + two failed `dbt-build-empty` runs. Session 31's six docs PRs ran mostly after the path-filter landed in #194, so later PRs cost ~0.
- **Stale status markers closed:** 24 (15 roadmap + 7 FOUNDATION_BACKLOG + 2 ADR).
- **OPEN_LOOPS net change:** -1 (deleted) + 2 (added) = +1.

**Cross-tracker updates applied in-session** (per the new #195 rule, retroactively applied to Session 31 itself):

- `docs/roadmap.md`: 15 flips landed in #192 (self-referential since this session IS the audit).
- `FOUNDATION_BACKLOG.md`: 7 flips landed in #193.
- `OPEN_LOOPS.md`: -1 / +2 landed in #193.
- `QUESTIONS.md`: Q2 still legitimately open; no change.
- `scripts/coverage_baseline.txt`: M-01 comment update landed in #196.

Session 31 doubles as the first exercise of the #195 rule, since every tracker got its update in the same session as the doc.
