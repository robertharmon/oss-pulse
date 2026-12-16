# Questions for the author

> Decisions the build agents can't make alone. Agents add a question here
> when they're blocked, then keep working on something else. The author
> answers inline whenever convenient. Agents check this file at the start
> of each session, act on answers, and move answered questions to the
> **Answered** section (with the date) so the reasoning stays findable.
>
> Rules for agents:
> - **Ask only what's genuinely the author's call:** scope, cost,
>   security, accounts, or an ambiguous spec. Anything the docs already
>   answer isn't a question.
> - **Give a recommendation** and the cost of each option, so the answer
>   can be one word.
> - **Say what's blocked** while the question is open.

Format:

```
### Q<N>. <one-line question>  (opened YYYY-MM-DD, blocks: <item>)
**Context:** …
**Options:** (a) … (recommended) — cost …  (b) … — cost …
**Answer:** _(author fills in)_
```

---

## Open

### Q2. Tie-break for `stg_repos.repo_name` / `stg_actors.actor_login` on same `created_at`?  (opened 2026-12-16, blocks: nothing)
**Context:** `stg_repos` and `stg_actors` (contract §4.4) pick the "latest-seen" natural key per PK via `ANY_VALUE(col HAVING MAX created_at)` over `stg_events`. If two rows for the same `repo_id`/`actor_id` share the exact `created_at` with different natural-key values, BigQuery's `ANY_VALUE` picks non-deterministically. Contract §4.4 says "latest-seen" without pinning a tie-break. Downstream `dim_repos`/`dim_actors` inherits whatever lands.

**Options:**
- **(a) Recommended.** Accept non-determinism and declare "ties are rare and either value is a valid 'current' name." Cost: zero code; tests 14 and 18 in `_unit_tests.yml` already avoid the tie case. Flaky M-01 only if two renames happen in the same TIMESTAMP tick for the same PK — effectively impossible.
- **(b)** Secondary order by `ingested_at desc` (then `ingest_run_id desc` as the ultimate deterministic anchor). Cost: a `ROW_NUMBER()` CTE replaces the `ANY_VALUE` one-liner in both staging models. Matches the pattern we used for `latest_successful_per_hour` in `stg_events` after Session 26's reviewer-round SF-1.
- **(c)** Store ALL seen names per PK as an array. Cost: contract change (§4.4 column shape) + dim rework. Rejected as overkill.

**Answer:** _(author fills in)_

## Answered

### Q1. How should commits be attributed once the bot account pushes?  (opened 2026-11-11, answered 2026-11-18)
**Context:** DECISIONS §9 says the author of a commit is Robert. With the
bot pushing branches and squash-merging PRs into `build/agentic`, GitHub
will show the bot as the PR author and merger. Squash-merge commits are
typically attributed to the PR's author, so the bot may also show up as
the commit author.

**Options:**
- **(a) Recommended.** Keep `git config user.name/email` as Robert on the
  agent's machine, so every commit the agent makes is authored by Robert
  and only *pushed* by the bot. When milestones are promoted to `main`,
  Robert does the merge, so `main`'s history shows Robert. The bot stays
  visible only as the PR opener on `build/agentic` PRs. Cost: the bot's
  name appears in PR lists.
- **(b)** Accept the bot as visible author/merger everywhere. It's honest
  about tooling, but it contradicts §9 as written.
- **(c)** The bot only pushes branches and opens PRs; Robert does every
  merge. Cost: every PR waits on Robert, which undoes the "agent merges"
  decision.

**Answer (2026-11-18):** (a). Recorded in DECISIONS §9 and
`docs/author_setup.md` §1.3 step 5.

**Moot per [ADR 0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md) (2026-11-20):** no bot account. Commits are both authored and
pushed by the author personally, so the attribution question doesn't
arise.
