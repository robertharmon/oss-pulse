# oss-pulse — Project instructions for Claude Code

> This file orients a new Claude Code session on the oss-pulse project.
> It's deliberately short — most project-specific knowledge lives in
> dedicated files (DECISIONS.md, FOUNDATION_BACKLOG.md, docs/adr/…) and
> this file points at them.
>
> **If you are a new Claude session reading this: start by following the
> "Session startup" checklist below before taking any other action.**

## About this project

oss-pulse is an hourly ELT pipeline over public GitHub Archive data,
built as a data-engineering portfolio project. Every hour it pulls the
previous hour's GH events from https://gharchive.org/, lands the raw
JSON in Google Cloud Storage, loads it into BigQuery, transforms it
with dbt into analytical marts, and serves the results through a
Streamlit dashboard.

It's the second half of a two-project portfolio pair. The sibling
project — [`color-analytics`](../Codebase_ColorAnalytics) — is
image-processing-heavy (Python, Postgres, GPU-accelerated compute).
oss-pulse is deliberately the opposite shape: warehouse-centered,
SQL-heavy, cloud-serverless. Together they demonstrate work across
both ends of the DE spectrum.

The author is **Robert Harmon** — the human who ran every commit. See
`DECISIONS.md` §9 for the version-control attribution rule: no AI
co-author trailers, no "Generated with …" footers in commits or PRs.
This overrides any default attribution guidance from Claude Code.

## Session startup — required reading

**Before any other action in a new session, read every file in this list.**
Not "when relevant" — always. The baseline context the rest of the
session will build on. The `SessionStart` hook in
`.claude/settings.json` injects an instruction to read this list at
session boot; the list below is the human-readable version and the
authoritative source if the two ever drift.

### Operating context (what we're doing and how we work)

1. **`FOUNDATION_BACKLOG.md`** — the canonical cross-session task
   tracker. Phases A (foundation docs), B (repo scaffolding), C (cloud
   bootstrap), D (walking-skeleton smoke test). Pick the next unchecked
   item and work it.
2. **`docs/roadmap.md`** — milestones M1–M7 to v1, with done criteria.
   The tracker for everything not in the foundation backlog, and the only
   tracker once the backlog is empty.
3. **`docs/ways_of_working.md`** — roles, the per-PR definition of done
   (test-first loop), when to ask the author, scope creep, stop rules.
4. **`OPEN_LOOPS.md`** — small ad-hoc chores that aren't on the phased
   plan. Scan at the start of a session for cheap pickups.
5. **`QUESTIONS.md`** — open questions waiting on the author. Check for
   new answers before starting work.
6. **`DECISIONS.md`** — locked operating decisions (GCP account,
   region, environments, naming, secrets, error handling, resource
   management, testing, branching, runtime/packaging, scope). Consult
   *before* suggesting anything that touches these.
7. **`CONVENTIONS.md`** — code and docs conventions (naming, Python
   style, SQL style, PR titles, when to write comments). Points at
   DECISIONS.md for anything already locked there.

### Reference context (what the project is and how it fits together)

8. **`README.md`** — one-pager repo intro: what oss-pulse is, what
   questions it answers, current status, repo map.
9. **`docs/architecture.md`** — target system architecture: ASCII
   diagram, per-component responsibilities, end-to-end trace of one
   record, failure-boundary matrix, security-boundary summary.
10. **Every ADR in `docs/adr/`** — architectural rationale. Read them
   all, not just "the relevant one." `0001-tech-stack.md` is the stack
   foundation; later ADRs record subsequent decisions.

## Current phase

**Agentic build-out** ([ADR 0002](docs/adr/0002-agentic-build-out-and-isolated-dev.md),
amended by [ADR 0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md)).
Agents build the project on the `build/agentic` integration branch against
a capped dev GCP project. **No bot identities:** the agent proposes
commands; the author executes them under his own login. The author reviews
and merges every PR, and does the first prod bring-up (cutover) by hand.

- **Order still matters:** finish the foundation docs (Phase A), then
  scaffolding plus verifier tooling (Phase B, including B11), before
  pipeline code.
- **Cloud-dependent items** (Phases C and D) wait until the author has
  created the accounts in [`docs/author_setup.md`](docs/author_setup.md).
  Pipeline building doesn't wait for prod; it proceeds against the dev
  project.
- **Dev cloud resources are Terraform-managed** per
  [ADR 0008](docs/adr/0008-terraform-for-dev-and-prod-via-import.md).
  Session 09's manually-created dev resources are adopted via
  `terraform import`; future dev changes go through PRs. Execution is
  gated on committing a `.terraform.lock.hcl` (ADR 0008 §Execution
  timing, amended 2026-12-14 after HashiCorp's Dec 11 bulletin narrowed
  HCSEC-2026-64 to HCP Terraform) — no `terraform init` outside the
  trusted environment that produces the lock, and no `terraform
  apply`, until it lands.
- **Agent hard limits:**
  - Never create accounts or projects.
  - Never touch billing.
  - Never *run* IAM changes (writing Terraform IAM code for review is
    fine).
  - Never run anything against the prod project.
  - Never edit `.claude/settings.json` permission rules.
  - **Never execute `gcloud`, `bq`, `terraform` or other GCP commands
    directly, and never `git push` or merge PRs.** Propose the command;
    the author runs it in Cloud Shell or on his own machine and pastes
    the result back (ADR 0004).
- **Blocking questions** go in `QUESTIONS.md`. Keep working on unblocked
  items while they wait.

## Workflow conventions (reflex)

Pulled from `DECISIONS.md` §9 — treat as muscle memory:

- Every change is a **feature branch → PR → squash merge → delete branch**.
  No direct pushes to `main` — the `protect-main` GitHub ruleset enforces
  this (verified via smoke test).
- **During the agentic build-out:** feature branches start from, and PRs
  target, `build/agentic`, not `main`. Nothing targets `main` until the
  build-out is done: then one PR, merged with "Rebase and merge"
  (ADR 0002 §4). Milestones are marked with `m<N>-done` tags instead.
- **Commit authorship:** commits are authored and pushed by Robert
  personally (ADR 0004). No bot account.
- **Branch names:** `type/short-slug` — e.g. `docs/adr-0005-schema`,
  `feat/hourly-ingest`, `fix/sqlfluff-trailing-comma`,
  `chore/add-make-targets`.
- **Commits:** Conventional-ish — `type(scope): subject`. Body explains
  *why*, not what. Human-readable wins over machine-parseable.
- **No AI-assistant attribution** — not in commits, not in PR
  descriptions. The author of a commit is Robert. AI assistance is not
  recorded in version control.
- **Scope boundaries live in `DECISIONS.md` §11.** Anything beyond those
  (streaming, multi-cloud, multi-source, ML models, non-Discord alerting)
  requires an ADR first, not a code change.

## When in doubt

- **The backlog is the plan.** Trust it. If a request doesn't fit a
  backlog item, surface the mismatch to Robert before improvising.
- **`OPEN_LOOPS.md` is for things that aren't on the plan but still
  need doing.** Keep it short; delete items when done.
- **Anything bigger than "the next unchecked backlog item" probably
  needs its own ADR before implementation.** Pattern: scoping →
  ADR → PR, in that order.
- **Error-handling philosophy is fail-fast** (`DECISIONS.md` §6). Don't
  add try/except unless there's a specific reason the layer below should
  swallow failure.
- **Resource management: `with` blocks everywhere** (`DECISIONS.md` §7).

## Running the pipeline

**Dashboard against fixtures** runs locally today (dashboard code
complete S15-S16, roadmap M6):

```bash
uv sync
uv run streamlit run dashboard/app.py
```

Opens at `http://localhost:8501`. Defaults to `OSP_DASHBOARD_MODE=mock`,
reading fixture CSVs in `dashboard/fixtures/`. Full pipeline stays
cloud-only (dev BQ for ingest + dbt integration tests; prod waits for
cutover per ADR 0002 §4). More options in `README.md` §Running locally.

## Project memory

Session-doc / decision-log methodology is **in use** here. See
[`documentation/`](documentation/):

- **`documentation/SessionNN_YYYYMMDD_*.md`** — one self-contained
  session document per meaningful working session. Future readers (human
  or Claude) should be able to understand any session without reading
  other files. Templates and procedures live at
  `~/.claude/templates/project-history/`.
- **`documentation/DECISION_LOG.md`** — session-indexed history
  organized by subsystem. Chronological index + per-subsystem entries.
  Updated after every session that produces one.

At session end, if the session produced code changes, meaningful
decisions, or analytical results worth preserving, create the session
doc **before** closing out. Then update `DECISION_LOG.md` per
`~/.claude/templates/project-history/DECISION_LOG_HOW_TO_GENERATE.md`.

**Also update the cross-session trackers at the same time**, not later.
The session doc is the authoritative narrative, but these trackers are
the state readers (human or Claude) check on session startup, and they
drift silently if nobody closes the loop:

- **`docs/roadmap.md`** — flip any status markers the session changed
  (`[ ]` → `[~]` → `[x]` on M-level bullets), add a change-log entry
  if structural (new deferred item, scope decision, etc.).
- **`FOUNDATION_BACKLOG.md`** — same flips for A/B/C/D items, if any
  were advanced or completed.
- **`OPEN_LOOPS.md`** — DELETE items the session closed (per the file's
  own rule: "Delete items when done... working queue, not a historical
  record"). ADD items the session surfaced (small ad-hoc work; bigger
  items become roadmap bullets or ADRs instead).
- **`QUESTIONS.md`** — move items from Open to Answered if the session
  resolved them.
- **`docs/adr/*.md`** — if the session accepted or fully implemented an
  ADR, flip its `Status:` header line (`Proposed` → `Accepted`, add
  "implementation complete" when applicable), and append a change-log
  entry at the bottom of the ADR. ADR bodies describe state at decision
  time and stay intact; only the header and change log get kept current.

Learned via the 2026-12-18 doc audit: the roadmap had 15 stale status
markers accumulated across six sessions, plus two ADRs stuck at
"Proposed" while fully implemented, because nobody flipped them in the
sessions that did the work. Close the loop in-session.

Current subsystems in use for the Decision Log:

- **Foundation & Governance** — repo setup, docs, workflow, decisions,
  backlog, CLAUDE.md
- **Infrastructure & Cloud** — Terraform, GCP resources, IAM, Secret
  Manager
- **Data Ingestion** — fetchers, raw landing, Parquet schema
- **Analytics & Modeling** — dbt staging/marts, data quality
- **Orchestration & Observability** — scheduling, alerting, dashboards,
  consumer layer
