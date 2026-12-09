# Session 18 — M4 red-team plan, HashiCorp CI breach, ADR 0008 (Terraform for dev + prod)

**Date:** 2026-12-09
**Status:** Complete. Three PRs merged: M4 red-team round plan (#121), ADR 0008 Terraform-for-dev-and-prod via import (#122), ADR 0008 cascade (#123). Terraform execution now gated on the HashiCorp CI breach advisory HCSEC-2026-64 clearing; dev BQ work paused until the gate lifts.
**Focus:** Open the session planning to resume M3 integration (BQ adapter), discover the HashiCorp CI breach mid-session, pivot to resolving a latent Terraform inconsistency the breach surfaced, cascade the decision across the docs that reference it.

---

## Table of Contents

1. [Overview](#1-overview)
2. [M4 red-team round plan (#121)](#2-m4-red-team-round-plan-121)
3. [The HashiCorp CI breach](#3-the-hashicorp-ci-breach)
4. [ADR 0008 — Terraform for dev and prod via import (#122)](#4-adr-0008--terraform-for-dev-and-prod-via-import-122)
5. [ADR 0008 cascade (#123)](#5-adr-0008-cascade-123)
6. [Patterns this session validated](#6-patterns-this-session-validated)
7. [What's next](#7-whats-next)
8. [Files changed](#8-files-changed)

---

## 1. Overview

Three PRs, one planned, two unplanned.

**Planned — M4 adversarial plan (#121).** Pre-writes the attack plan for M4's end-of-milestone red-team round, same shape as the final-round plan from Session 17. ~18 attempts across eight areas (staging transforms, stg → fct, each of the four marts, R-07, build-window semantics).

**Unplanned — ADR 0008 and its cascade (#122, #123).** The session opened intending to start M3 integration work (BQ adapter) after a brief author_setup walkthrough. Three things surfaced during that opening:

1. **Author setup Part 2 is done** — Session 09 (2026-12-01) executed it end-to-end. I had carried forward a wrong assumption.
2. **The real gate is dev Terraform apply**, which has never happened — Terraform declares dev resources but Session 09 created them by hand via `gcloud`/`bq`, and the two haven't been reconciled.
3. **The HashiCorp CI breach** (announced 2026-12-05, HCSEC-2026-64) forbids running Terraform right now anyway. Pure Terraform: wait. Mixed `bq mk` stopgap: possible but adds complexity.

The resolution landed as ADR 0008: pure Terraform, dev adopted via `terraform import`, execution deferred until the breach clears. Cascade PR (#123) applies the decision to five follow-up locations.

**Why this is a single session, not three.** The M4 plan was a 20-minute warm-up before the real work began. The ADR + cascade took the rest of the session, and they're the substantive content — same date, one logical unit.

**Quantitative state at session end:**
- Live tests: 530 (unchanged — no code PRs this session).
- FM coverage baseline: 21 IDs (unchanged).
- New ADR: 0008 (first since 0007 in Session 14).
- **New external gate:** HashiCorp CI breach. Blocks `terraform init`, `terraform apply`, and provider upgrades until "safe to resume" statement.

## 2. M4 red-team round plan (#121)

**Scope.** `docs/m4_red_team_plan.md`. Same shape as `final_red_team_plan.md` from Session 17, but targeting dbt's **internal** correctness — staging rules, fact grain, mart math, R-01…R-07, M-01…M-07 — rather than inter-stage boundaries.

**~18 attempts across eight areas:**

1. Staging transformations: §4.2 rule ordering (suppress → OOR → dedup); failed-attempt row leakage; unknown `event_type`.
2. `stg_events → fct_events` (R-03): null payload, Unicode event_id.
3. `mart_trending_repos` (R-04, M-07): repo renamed mid-window; zero-activity repo; one-repo-only metamorphic.
4. `mart_language_share` (§5.4, §5.7, M-03): multi-language actor; `(unknown)` rollup; actor relabel invariance.
5. `mart_contributor_concentration` (R-05, M-04, M-05): perfectly balanced repo; scale invariance; single-contributor edge.
6. `mart_time_of_day_activity` (R-06): UTC midnight boundary; floating-point drift.
7. R-07: all-replay-failed hour; 3-hour boundary.
8. Build-window semantics: FM-17 late-hour replay; uningested-hour silent-missing.

Order (newest-code-first), stop rule (3 clean in a row), expected outcome (1-3 bugs likely; flag if >4), NOT-in-scope list, and cross-ref with the final-round plan at the one overlap point (FM-17).

**Pattern applied:** "writing an attack plan is an engineering artifact, not a doc chore" (surfaced in Session 17). This plan took ~20 minutes to write but forced enumeration of every mart's failure-mode surface area. Candidate to re-use for every future milestone before its round.

## 3. The HashiCorp CI breach

**What happened.** HashiCorp disclosed a CI-systems compromise on 2026-12-05 (advisory HCSEC-2026-64). Third-party analysis (Aikido) reports two bot accounts were used to run credential-stealing workflows across 12 repos, exfiltrating what's described as production and staging release signing keys, an Artifactory token, a Terraform Registry sync token, and multiple GitHub tokens. HashiCorp's own position: contained, keys rotating, no evidence any published release is compromised.

**How it entered this session.** The author surfaced it as news-of-the-day mid-session while asking about dev Terraform apply. It immediately became load-bearing: our next intended step was `terraform apply` against dev, and every advisory said "pause."

**Advisory guidance.** Pin existing versions, suspend auto-upgrades, retain lock files, avoid new releases until HashiCorp confirms rotation is complete.

**Project's exposure.** `terraform/versions.tf` pins `terraform ~> 1.17.0` and `google ~> 6.0` — both permissive; a malicious patch release could in theory be pulled by a fresh `terraform init`. Separately, **no `.terraform.lock.hcl` is committed in the repo** — the project is missing exactly the pinning mechanism the advisories lean on. That gap pre-exists the breach and would have been a problem on the first real `terraform apply` either way.

**Actions taken:**
- No `terraform init` or `apply`.
- ADR 0008 §Execution timing documents the three gates that need to hold before execution is approved.
- Lock-file commit is step 1 of the ADR's implementation plan, so when the breach clears, the first move is also the fix for the pre-existing lock-file gap.

**Project-timeline impact.** M3 integration work (BQ adapter, Cloud Run entrypoint) is paused. M4 is paused. Cutover is paused. Agent still has non-BQ work to do during the pause (session docs, more red-team plans, polish, doc coverage).

## 4. ADR 0008 — Terraform for dev and prod via import (#122)

**The latent problem the breach surfaced.** The current state was operationally inconsistent before the breach — the breach only forced the discussion. Specifically:

- Dev resources exist in GCP from Session 09's manual `gcloud`/`bq` creation.
- Terraform (Sessions 14-15) declares the same dev resources.
- Terraform has never applied to dev — plan only.
- A naive `terraform apply` would hit "already exists" errors or worse.

**Decision.** Single Terraform module manages both dev and prod. Session 09's manually-created dev resources are adopted via `terraform import` — not destroyed and recreated.

**Portfolio framing drove the choice.** The ADR considers three alternatives and rejects two:
- **Alt A — Formalize "dev = manual, prod = Terraform."** Weakens the portfolio IaC story (ADR 0001 says IaC for GCP); loses drift detection; loses tear-down-rebuild; reproducibility depends on the author's `gcloud` muscle memory + `author_setup.md` staying current.
- **Alt B — `bq mk` stopgap during the breach pause.** Mixes two tools for one job during the interim; the project has no deadline, so the pause is fine.
- **Alt C — Destroy and recreate Session 09's dev resources.** Loses kill-switch drill history; invalidates WIF provider that GitHub Actions trusts (would also need to update the `GCP_DEV_WIF_PROVIDER` repo variable); fragile at exactly the moment Terraform should feel safe.

**Reading of "proper option":** the discussion with the author made it clear that "proper" isn't universally defined — Path A and Path B are both legitimate. The portfolio framing tipped the decision because ADR 0001 named Terraform and the README promises IaC-for-GCP; walking back to half-Terraform now would weaken a committed story. `terraform import` is also a legitimate DE skill worth demonstrating cleanly in its own right.

**Execution timing.** Three gates:
1. HashiCorp issues "safe to resume" on HCSEC-2026-64.
2. `terraform init` succeeds in a trusted environment and produces `.terraform.lock.hcl`.
3. Lock file committed.

**Implementation plan.** 8 PRs: lock file → backend audit → 4 import PRs by subject (SAs, bucket + killswitch, WIF, IAM) → 2 dev apply PRs (datasets, remaining). Each PR's done-when: `terraform plan: no changes` on the dev side.

**ADR status: Proposed.** Amended to **Accepted** once the first dev apply succeeds end-to-end (per §Review date).

## 5. ADR 0008 cascade (#123)

Same shape as the ADR 0006 cascade (Session 13) and ADR 0007 cascade (Session 14). Five follow-up locations:

| File | Change |
|---|---|
| `docs/author_setup.md` §2 | Header note: executed 2026-12-01; kept as historical; future dev under Terraform per ADR 0008; execution deferred. |
| `CLAUDE.md` current-phase | New bullet naming ADR 0008 + breach-gated execution hold. |
| `docs/access_matrix.md` §3 | New bullet on dev Terraform management, preserving the state-bucket-is-the-one-exception note. |
| `FOUNDATION_BACKLOG.md` C10 | Status mark `[ ]` → `[~]`, with a `Status (2026-12-09)` sub-bullet. |
| `terraform/README.md` | Two new sections — "Adding a dev resource" and "Adopting an existing dev resource into state." |

**No `bash run` or `bash syntax-only` blocks added** — executable-docs verifier runs unchanged at 16 tagged blocks.

**Nothing in the cascade requires execution to be unblocked.** The follow-ups are pure documentation; they describe what *will* happen, pointing at the ADR for the when. This keeps the docs consistent with the committed decision even while execution waits on HashiCorp.

## 6. Patterns this session validated

**"Check ADRs before any infrastructure PR" — saved by the earlier memory.** The memory from Session 16 (`check-adrs-for-subsystem-before-pr.md`) got invoked when I was about to walk the author through author_setup Part 2 without checking whether it was already done. Reading the Decision Log surfaced S09's completion. Without that habit, the session would have started with 30 minutes of "run these commands" for commands Session 09 already ran, then unwound. The 30-second grep cost is firmly earning its keep.

**The user pushback pattern is reliable.** Three user interventions reshaped this session:
1. "Walk me through the author setup" — triggered the discovery that it was already done.
2. "Is there a term for the kind of breakdown you just provided?" and follow-up questions — exposed my framing confusion around `bq mk` vs Terraform.
3. "Is there a world where it's either Terraform or bq mk, not both?" — surfaced that my "mixed approach" proposal was over-engineered. Simplified the ADR decision to a clean either/or.

Each intervention saved a wrong turn. Worth keeping in mind as a pattern: when a user asks "wait, could this be simpler," the answer is usually yes, and the simpler approach is usually the right one.

**ADR-cascade pattern repeated cleanly.** This is the third ADR in a row (0006, 0007, 0008) that landed as "ADR PR → cascade PR → optional execution later." Shape is stable:
- ADR lists follow-ups by file with specific line targets.
- Cascade PR touches exactly those files, commit message enumerates them.
- Execution (if any) is a separate PR gated on external conditions.

**External events reshape plans in real time.** The HashiCorp breach wasn't in this session's forecast at session start. The ability to assimilate it, change direction, and still produce coherent output (the ADR + cascade) rather than freezing is a real skill — and the session's user-pointed ability to pause and consult web searches made it tractable.

## 7. What's next

**Primary gate: HashiCorp CI breach.** Nothing Terraform-touching moves until HCSEC-2026-64 clears.

**Secondary gate: Dev Terraform apply.** Once the breach clears, ADR 0008's 8-PR implementation plan burns down. Only after that can M3 integration work (real BQ adapter) begin.

**What's agent-doable during the pause (unchanged from Session 17 close):**

- **Executable-docs coverage pass** — scan CLAUDE.md, CONVENTIONS.md, ADRs for `bash` blocks worth tagging. Minor hygiene.
- **M7 kill-switch red-team addendum** — the final-round plan has three alerting attempts but no kill-switch drill scenarios. Pre-writeable now.
- **More red-team plans** if any milestone's plan is thin.
- **Dashboard preview-renderer** — explicitly declined earlier; reviewing live is the plan.
- **Terraform lock-file analysis / backend-bucket readiness check** — can inspect state without running `terraform init`, flag what the first execution PR will need.

**My pick for next session:** check HashiCorp's advisory status first — if it's cleared, step 1 of ADR 0008 implementation (lock file). If not, M7 kill-switch red-team addendum (same shape as #119 and #121, small).

**Still blocked:** M3 integration, M4 everything, M7 cutover.

## 8. Files changed

**Docs (#121).**
- `docs/m4_red_team_plan.md` (new)

**Docs (#122).**
- `docs/adr/0008-terraform-for-dev-and-prod-via-import.md` (new)

**Docs (#123).**
- `docs/author_setup.md` (header note on Part 2)
- `CLAUDE.md` (current-phase bullet)
- `docs/access_matrix.md` (§3 bullet)
- `FOUNDATION_BACKLOG.md` (C10 status mark + sub-bullet)
- `terraform/README.md` (two new sections)

**No code changes.** No new infrastructure, no test changes, no coverage-baseline edits.
