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

- [ ] **s1 `upload_parquet` docstring claims caller owns `storage.Client`
  via `with` — but `google.cloud.storage.Client` doesn't implement the
  context manager protocol.** Discovered 2026-12-14 while writing the
  s2 integration test. The claim at
  `ingest/src/osp_ingest/s1_gharchive_hour_to_gcs_parquet.py:468`
  (and neighbors) should either say "the caller owns the
  `storage.Client` lifetime (the SDK has no `close`; GC cleans the
  urllib3 pool)" or route through a wrapper. Docs-only fix.

- [ ] **s2 `load_hour` doesn't accept run-level labels; `RunConfig.labels`
  only flow to the audit load job, not the raw load job.** Surfaced in
  PR 2's review (2026-12-15). `load_hour`'s raw load carries its own
  `{"component": ingest_run_id}` label today; cost_model §10's
  `component` / `env` attribution breaks down for the raw-table load
  job. Fix: grow `load_hour` to accept `labels: dict[str, str]`, merge
  with the per-attempt label, and have `main()`'s `load_fn` plumb
  `run_config.labels` in. Needs tests in s2's unit suite and the
  spec-reconstructor's output check.

- [ ] **Language-lookup orchestrator doesn't drop staging at start;
  partial staging from a prior crash → duplicate rows after swap.**
  Surfaced in PR #157's review (2026-12-15). `run_language_once` runs
  `load_cache_rows` (WRITE_APPEND) → `swap_staging_to_cache` →
  `drop_table` in sequence. If a prior weekly run crashed between
  `load_cache_rows` and `drop_table`, next run's WRITE_APPEND appends
  the merged set to the stale staging table, then `CREATE OR REPLACE
  TABLE … AS SELECT * FROM __staging` ships duplicates to the cache
  — breaking `data_contract.md` §5.7's "one row per `repo_id`" grain.
  Narrow risk (weekly job, specific crash window) but real. Fix: add
  a `bq_client.drop_table(staging_fqn, ...)` call at the start of
  `run_language_once`, with a matching test extension; or switch
  `bq_io.load_cache_rows` to WRITE_TRUNCATE. Resolve before cutover.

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
