# ADR 0004 — No bot identities; the author is the single human in the loop

> **Status:** Accepted
> **Date:** 2026-11-20
> **Authors:** Robert Harmon
> **Supersedes, in part:** [ADR 0002](0002-agentic-build-out-and-isolated-dev.md) §2 (agent identities) and §4 (bot-driven merges into `build/agentic`). Everything else in ADR 0002 — the two capped projects, the kill switch, the ruleset shape, test-first + verifiers, and author-run cutover — stands.

## Context

[ADR 0002](0002-agentic-build-out-and-isolated-dev.md) (2026-11-11)
designed the agentic build-out around **two bot accounts**:

- A **bot GitHub account** with Write access to the repo, so the agent
  could push branches, open PRs, and squash-merge into `build/agentic`
  without the author's hands on each merge button.
- A **bot Google account** sitting on the agent machine with permission
  to impersonate `osp-builder-dev`, so the agent could run BigQuery
  queries and dbt builds in dev from its own terminal.

The driver, stated plainly in ADR 0002's Context: *"the author had much
less time for the project than at the start."* Bot accounts were the
mechanism for keeping agent throughput high while limiting what the agent
could do if misbehaving.

On 2026-11-20, mid-way through executing `docs/author_setup.md` Part 1,
the author asked what was actually lost by eliminating both bots and
staying in the loop personally on every push and every GCP action. The
honest answer was: **less than the cost of maintaining them, for this
project.** Specifically:

- **CI's access to dev BigQuery uses Workload Identity Federation**
  ([`author_setup.md`](../author_setup.md) §2.5), not the bot Google
  account. WIF survives any bot-account decision, so CI is unaffected.
- **The lock hook** (`scripts/lock_paths_hook.py`) and the subagent
  role definitions in `.claude/agents/` identify agents by Claude Code's
  hook input, not by git author or GCP identity. Role separation
  survives without the bots.
- **The bot Google account's only purpose was to put a GCP credential on
  the agent machine.** With the author running every GCP action in Cloud
  Shell personally instead, **there is zero GCP credential on the agent
  machine, ever.** That is strictly stronger than the ADR 0002 posture,
  which placed a narrow credential there.
- **The bot GitHub account's only purpose was async merge throughput.**
  Across the expected PR volume for M3–M7 (roughly 20–30 CODEOWNERS-free
  PRs over the remaining build-out), the merge-click cost to the author
  is bounded at ~10 minutes total, spread over dozens of sessions.

The author's original time-scarcity was the right concern; a bot account
layer turned out not to be the right answer to it. Skipping the layer is
simpler and, on the GCP side, safer.

## Decision

### 1. No bot accounts

- **No bot Google account.** The author takes every action against GCP
  personally — in the Cloud Console or Cloud Shell, under his own
  identity. The agent proposes commands; the author executes them. There
  is no GCP credential on the agent machine during the build-out.
- **No bot GitHub account.** The author's own GitHub account is the only
  human identity on the repo. Commits are authored and pushed as the
  author. PRs are opened by the author; merges into `build/agentic` are
  performed by the author.

### 2. The agent's role, restated

- The agent writes code, writes PR descriptions, proposes git commands,
  and proposes `gcloud` / `bq` / `terraform` commands.
- The agent does not push. It stages work and tells the author what to
  run. When CI reports back, the author pastes the result (or screenshot)
  for the agent to act on.
- Subagent role separation (test-writer / reviewer / spec-reconstructor
  / red-team) is unchanged. The lock hook continues to enforce file-tool
  roles by hook input.

### 3. Merges into `build/agentic`

- The author merges every PR into `build/agentic` personally. Required
  status checks in `protect-build-agentic` still apply; the merge button
  stays gated on them. The bypass list stays empty.
- CODEOWNERS no longer serves the "which PRs need the author" sorting
  function (every PR needs the author now anyway). It stays in place as
  documentation of which files matter, and so that the final
  `build/agentic → main` PR gets its author review on the right paths.

### 4. CI's dev identity is unchanged

CI continues to authenticate to dev BigQuery through Workload Identity
Federation ([`author_setup.md`](../author_setup.md) §2.5). The WIF setup
is unaffected by this ADR: it never used the bot Google account.

### 5. Deny rules in `.claude/settings.json` still apply

The deny rules from ADR 0002 §2 (block `gcloud billing`, `gcloud iam`,
`gcloud projects`, commands naming the prod project ID, and edits to
`.claude/settings.json` itself) remain. They are defense in depth
against the agent proposing a command that an inattentive author might
paste without reading. The agent can never execute these itself under
this ADR, but the deny rules protect against the shell cases where the
agent *could* run a shell command on the author's machine for other
reasons (test runs, linters, etc.).

## Alternatives considered

- **Keep both bot accounts (ADR 0002 as written).** Highest agent
  throughput. Rejected on the GCP side because it puts a credential on
  the agent machine that no scheme eliminates the way "author in Cloud
  Shell" does. Rejected on the GitHub side because the throughput gain
  is bounded at ~10 minutes of saved author time over the whole
  build-out, against the maintenance cost of a second Google account,
  a second GitHub account, a classic PAT with 90-day rotation, and a
  forwarded Gmail inbox.
- **Keep the GitHub bot, drop the Google bot ("Option C" in the
  discussion).** Preserves async PR throughput; eliminates the
  on-machine GCP credential. Rejected because the author would rather
  see every merge land in person for a project of this size, and
  because the GitHub bot still carries the 90-day-token rotation and
  the forwarded-inbox overhead.
- **Keep the Google bot, drop the GitHub bot.** Nobody asked for this;
  listed for completeness. The Google bot is the higher-risk of the
  two (GCP blast radius > GitHub blast radius for this repo), so if
  only one bot survives it should be the GitHub one, not the Google
  one.

## Consequences

**Positive:**
- **No GCP credential on the agent machine.** Strictly stronger than
  ADR 0002: the only cases where GCP could be accessed from the agent
  machine are those where the author pastes a command and runs it, so
  the author's cognitive check on every GCP action is a hard gate, not
  a soft one.
- **No bot accounts to create, maintain, or rotate.** No bot Gmail, no
  mail forwarding, no classic PAT, no 90-day rotation reminders, no
  second GitHub identity in audit trails.
- **Simpler threat model.** One human identity, one set of
  credentials, one audit trail.
- **Cleaner portfolio narrative.** "Agent proposes, author executes"
  is honest about the collaboration shape and avoids claiming agent
  autonomy the project doesn't actually use.
- **`docs/author_setup.md` Part 1 collapses substantially.** §§1.2 and
  1.3 (bot accounts) and parts of §1.4 are deleted. §2.2 drops the
  bot-account grant. §2.4 (agent-machine gcloud login) is deleted
  entirely — the agent machine never logs into GCP.

**Negative / cost:**
- **Every push waits for the author.** No async agent progress on git.
  The author must be present for commits to land.
- **Every GCP action waits for the author.** Measurement-heavy work
  (M3 ingest runtime measurements, M4 dbt dry-runs against dev,
  M5 Terraform plans) runs at the author's pace of Cloud Shell
  paste-cycles instead of the agent's pace.
- **~20–30 extra merge clicks for the author** across M3–M7, each ~15
  seconds, spread over dozens of sessions. Bounded cost; not zero.
- **Session throughput is author-limited.** A session ends when the
  author stops being available, not when the agent runs out of work.

**Neutral but worth noting:**
- The `protect-build-agentic` ruleset's "Required approvals: 0"
  configuration from Session 07 Step 1.1 remains correct under this
  ADR: there is no bot for the ruleset to constrain, and the author
  will self-merge after reviewing. The ruleset still enforces required
  status checks and blocks force-pushes / deletions, which is the part
  that matters.
- The single final `build/agentic → main` promotion (ADR 0002 §4) is
  unchanged. CODEOWNERS fires on that PR as designed.
- The author's Owner login on the agent machine is still a concern
  (ADR 0002 Context's "powerful logins on disk" finding). Under this
  ADR, the author's **Google** login is never on the agent machine
  because he operates GCP via browser-based Cloud Shell. His
  **GitHub** login is on the agent machine, as it was before ADR 0002,
  and `main`'s approval requirement is what limits blast radius there.

## Review date

Revisit at cutover, or earlier if:

- The author's merge-click or Cloud Shell paste-cycle load becomes
  unsustainable in practice (i.e., sessions are routinely stalling
  because the author isn't available to click through actions).
- A security incident on the agent machine occurs that would have been
  bounded differently by the ADR 0002 bot-account setup.
- The project adds a second human contributor, which changes the
  "single human in the loop" shape this ADR relies on.

## References

- [ADR 0002](0002-agentic-build-out-and-isolated-dev.md) — the design
  this one partially supersedes. §§1, 3, 5, 6 of ADR 0002 are
  unaffected.
- [`docs/author_setup.md`](../author_setup.md) — will be rewritten to
  match this ADR in the follow-up PR tracked in
  `FOUNDATION_BACKLOG.md`.
- [`DECISIONS.md`](../../DECISIONS.md) §9 — will be rewritten to remove
  the "bot pushes, commits authored as Robert" language.
- Session 07 doc
  (`documentation/Session07_20261120_author_setup_walkthrough.md`)
  §§3–4 — context for the decision, including the Option A / B / C
  framing the author chose from.
