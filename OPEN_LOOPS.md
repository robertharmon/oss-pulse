# Open Loops

> Small ad-hoc tasks that don't belong in `FOUNDATION_BACKLOG.md` (which
> tracks phased foundation work) and don't individually warrant their own
> dedicated session or PR. Pick things off opportunistically — at the start
> or end of a session, when context is thin, or when a cheap chore pairs
> naturally with other work.
>
> Delete items when done rather than marking them complete; this file is a
> working queue, not a historical record. The commit history is the record.

Status markers:
- `[ ]` open
- `[~]` in progress (someone is actively working on it)
- `[-]` deliberately dropped (keep with a reason so it doesn't come back)

---

## Housekeeping

- [ ] **Add GitHub repo topics** — go to
  https://github.com/robertharmon/oss-pulse → ⚙ next to **About** → paste:
  `data-engineering elt dbt bigquery terraform portfolio-project`
- [ ] **Enable auto-prune of stale remote-tracking refs** — run
  `git config --global fetch.prune true` so merged-and-deleted remote
  branches get cleaned up on every `git fetch`, no `--prune` flag needed.
  (Global config change; not a repo-local setting.)

## Code cleanups

- [ ] **`fct_events` has no `is_incremental()` daily-partition filter.**
  Added 2026-12-16 when `fct_events` landed. The model is configured
  for `incremental` + `insert_overwrite` on daily `event_hour`
  partitions (contract §5.1), but every build scans all of `stg_events`
  because there's no `WHERE date(event_hour) IN ...` filter under
  `{% if is_incremental() %}`. Fine at dev-CI volume (empty). The
  daily-build runner needs to pass ADR 0003 §3's "yesterday + up to
  4 catch-up days" set as a dbt var; the model's `where` clause
  reads that var. Lands with the daily-build-scheduling PR before
  cutover.

- [ ] **Two dev-only `on-run-start` CREATE TABLE IF NOT EXISTS hooks
  in `dbt_project.yml` paper over missing tables at cutover time.**
  Added 2026-12-16 (backfill twin) and extended 2026-12-16 (language
  cache) as the pragmatic fix for dbt-bigquery's unit-test compile
  needing the sources to exist:
  - `raw_gharchive_events_backfill` — ADR 0003 §3 defers creation to
    the first backfill run; `CREATE TABLE IF NOT EXISTS ... LIKE
    raw_gharchive_events`.
  - `repo_primary_language` — ADR 0006 §4 says the osp-language-prod
    job creates it via CREATE OR REPLACE; dev CI never runs the
    lookup, so an explicit column-typed CREATE mirrors contract §5.7.
  Both are dev-guarded (`target.name == 'dev'`). Long-term cleaner:
  declare BOTH tables in Terraform for both dev and prod. The cutover
  runbook needs an equivalent bootstrap step in prod before the first
  dbt build (otherwise `dim_repos`'s LEFT JOIN against the cache
  source fails to compile, same symptom as last PR's backfill-twin
  gap). Hooks get deleted when Terraform owns the schemas.

## Code cleanups

- [ ] **`dbt-build-dev` merge-tier scoping — state-selectors.** Every
  merge to `build/agentic` fires a full `dbt build` at ~1.66 GiB. Session 29
  saw six merges exhaust the daily 10 GiB BQ quota (S29 doc §6, Session 29
  learning §2). The S27 CI tier split prevents PR-churn exhaustion but not
  merge-velocity exhaustion. Scoping `dbt-build-dev` to `state:modified+`
  (changed models + descendants) would cut per-merge cost ~5-10×. Needs
  CI-side state artifact cache (e.g. upload `target/manifest.json` as an
  artifact after each merge, pass as `--state` to subsequent runs).
  Not a cutover blocker (prod won't see this velocity) but tightens
  portfolio-build cadence.

- [ ] **Extend contract-schema diff to §5.1 + §5.2 (`fct_events`,
  `dim_*`).** PR #187's verifier compares markdown column tables in
  §5.3–§5.6 against `dbt/models/marts/schema.yml`. §5.1 and §5.2 describe
  columns as inline prose, not tables — the parser skips them. Two fix
  options: (a) write a prose-parser pass, or (b) convert §5.1 / §5.2
  column descriptions to markdown tables and let the existing parser
  cover them. (b) is cheaper + keeps the contract shape consistent.
  Non-urgent; CODEOWNERS review currently catches drift there.

- [ ] **Pre-commit's mypy hook stashes unstaged changes, forcing commit
  gymnastics when a signature-widening touches both a non-test file and
  its tests in different commits.** Surfaced in PR #153 (M4 b bq_io
  adapter, 2026-12-15). Scenario: `drop_table`'s signature widened to
  accept `labels`; tests updated to call with `labels`. Splitting this
  into a test-only + impl-only pair (required by `commit-paths`) hits
  a deadlock — pre-commit stashes the unstaged side, then strict
  mypy's `warn_unused_ignores` (or `call-arg`, depending on ordering)
  fires on the half-updated view. The PR landed by rewriting history
  so stubs included the final signatures from the start, but the
  underlying hook behavior remains.

  Fix candidates: (a) run mypy outside pre-commit (make it a CI-only
  check); (b) configure the hook to not stash unstaged changes
  (`verify_only_staged_files: false` or equivalent); (c) accept
  `--no-verify` as the documented escape for signature-widening
  splits. (a) or (b) preferred; both preserve the dev-loop signal
  without the deadlock.

## Things to double-check once CI exists (B6 landed 2026-11-18; author action)

- [ ] **Add CI status checks to the `protect-main` ruleset** — the
  "Require status checks to pass" rule is currently in the ruleset but
  its list of required checks is empty. Once CI jobs exist (B6), add
  each job's name (`lint-python`, `typecheck`, `lint-sql`,
  `test-python`, `terraform-fmt`, `terraform-validate`, `secret-scan`)
  to that list so merges are blocked when any check fails.

## Things to double-check once the first ADR lands (gated on A4)

- (will be populated based on what A4 reveals needs follow-up)

---

## How to add items

Keep entries short and self-contained. If an item needs more than a few
lines to describe, it probably belongs in `FOUNDATION_BACKLOG.md` or
deserves its own session rather than a line in this file.

Each entry should answer: **what** needs doing, **why**, and **where/how**
to do it. The "where/how" is especially important — this file exists so
that items can be picked up with zero context-switching cost.
