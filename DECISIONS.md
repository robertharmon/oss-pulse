# oss-pulse — Operating Decisions

> One-paragraph answers to the questions every subsequent choice depends on.
> Any decision here only changes with a replacement entry below and a note in
> the commit message. If a later ADR supersedes something here, link it.

## 1. GCP account

> **Amended 2026-12-01 by [ADR 0005](docs/adr/0005-personal-google-account.md).**
> Google's per-phone-number signup limit blocked creating a dedicated
> account, so in practice the author's existing Google account
> (`RobertHarmon0@gmail.com`) is used. Project-level isolation (separate
> dev/prod projects, kill switch, quotas, dataset expiration) is
> unchanged.

Dedicated Google account used only for this project (not personal Gmail).
Separates billing, IAM, and audit trails from any real-identity account.

Billing cap: **$0/month target**, enforced on **both** projects
([ADR 0002](docs/adr/0002-agentic-build-out-and-isolated-dev.md)). Only some of the mechanisms below actually
*cap* spend. The others only notify:

- **Hard caps:**
  - **Billing kill switch.** A budget triggers a small Cloud Run function
    that unlinks billing when spend crosses $2/month (dev) or $5/month
    (prod). Notifications lag, so a small overshoot is possible. Unlinking
    stops every service in the project, and Google warns that resources
    might be irretrievably deleted. That's acceptable because all project
    data is re-derivable from GH Archive.
  - **BigQuery custom query quota** of 10 GB scanned/day per project
    (queries only; it doesn't cap storage).
  - **7-day default table expiration** on dev datasets, plus a 7-day
    lifecycle-delete rule on the dev bucket, which bound dev storage.
- **Notifications only:** Google budget email alerts (dev: $1 and $2;
  prod: $1 and $5). **Budget alerts send email; they do not stop
  spending.**
- **Design choice:** prefer serverless-and-free services (Cloud Scheduler,
  Cloud Run, Streamlit Community Cloud) over always-on VMs.

If a specific learning exercise requires a paid resource (e.g., a Kestra
VM for 2 weeks of orchestrator practice), it's an explicit, time-boxed
decision logged as an ADR, not a drift.

**Project IDs** (locked at project creation, cannot change):
- `oss-pulse-dev-<yyyy>`: dev.
- `oss-pulse-<yyyy>`: prod.

Both are billed and capped as above. Both are created by the author,
never by an agent.
**Project numbers:** recorded in `terraform/outputs.tf` after bootstrap.

## 2. Region

`us-central1` for everything (GCS, BigQuery, Cloud Run if used).

- Best free-tier availability on BigQuery
- Lowest egress costs
- No cross-region data movement — a single-region project avoids an entire
  class of latency and billing surprises

Multi-region datasets are explicitly not used. If regulatory or latency
reasons later demand it, that's a new ADR.

## 3. Environments

Two environments only: `dev` and `prod`, **each in its own GCP project**
([ADR 0002](docs/adr/0002-agentic-build-out-and-isolated-dev.md)).

- `dev` lives in `oss-pulse-dev-<yyyy>`. It's the working environment
  for the author and for agents. Loose data, loose schedules, capped
  spend (§1). Under [ADR 0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md)
  agents hold no GCP credential; every dev action is run by the author
  in Cloud Shell. `osp-builder-dev` is the attached identity on the dev
  Cloud Run jobs; it reaches only BigQuery and the dev bucket. Datasets
  suffixed `_dev`.
- `prod` lives in `oss-pulse-<yyyy>`. It's the "running pipeline"
  environment, scheduled by the orchestrator. Datasets suffixed `_prod`.
  Agents have no credentials for this project.

Dataset suffixes stay even though the projects already separate the
environments. A query aimed at the wrong project then fails with "dataset
not found" instead of silently reading the other environment's data.

No `staging`. For a solo project, three environments is theater — the
dev/prod split alone exercises the right habit (don't develop against prod)
without adding a tier that will go unused.

Promotion from `dev` to `prod` happens through a PR merge, not a manual
copy. The one exception is prod's first bring-up (the cutover), which the
author runs by hand from a runbook (ADR 0002 §6).

## 4. Naming conventions

Steal the spirit of color-analytics' CONVENTIONS.md: filenames and
identifiers carry meaning out of context, specific over categorical,
vocabulary consistent.

Specifics for oss-pulse:

- **GCP project IDs:** `oss-pulse-dev-<yyyy>` (dev), `oss-pulse-<yyyy>` (prod)
- **GCS buckets:** `osp-<purpose>-<env>` — e.g. `osp-raw-events-dev`,
  `osp-terraform-state`
- **BigQuery datasets:** `osp_<layer>_<env>` — e.g. `osp_raw_dev`,
  `osp_staging_dev`, `osp_analytics_prod`
- **BigQuery tables:**
  - Raw: `raw_<source>_<entity>` — e.g. `raw_gharchive_events`
  - Staging: `stg_<entity>` — e.g. `stg_events`, `stg_repos`
  - Marts facts: `fct_<grain>` — e.g. `fct_events`
  - Marts dimensions: `dim_<entity>` — e.g. `dim_repos`, `dim_actors`
  - Marts analytical: `mart_<question>` — e.g. `mart_trending_repos`
- **Service accounts:** `osp-<role>-<env>@...` — e.g. `osp-ingest-prod`,
  `osp-dbt-dev`
- **Secret Manager entries:** `osp_<purpose>` — e.g.
  `osp_discord_webhook_url`
- **Python modules:** snake_case; pipeline stages prefixed `sN_` where
  ordering matters
- **dbt models:** match the BigQuery table they produce
- **Terraform resources:** mirror the GCP name, no extra prefixes

## 5. Secrets policy

Zero secrets in the repo. Ever. Not in `.env` files, not in
`terraform.tfvars`, not in notebook outputs, not in commit messages.

- Pipeline secrets live in Google Secret Manager. The exceptions, each
  listed with its reason in `docs/security.md` §3: the dashboard key
  (Streamlit secrets) and CI's Discord webhook (a GitHub Actions
  environment secret). (The bot GitHub token exception was removed by
  [ADR 0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md).)
- CI reads them from GitHub Actions secrets, scoped per environment
- Local dev reads them via `gcloud secrets versions access` — never from a
  file
- `gitleaks` runs as a pre-commit hook and as a CI job; a secret-shaped
  string blocks the commit
- Service account keys are not created. Workload Identity Federation is
  used wherever possible. **One exception:** the Streamlit dashboard's
  read-only key, because Streamlit Community Cloud can't use WIF. It's
  created in Cloud Shell, never leaves it except into Streamlit's app
  secrets (a Secret
  Manager copy would be one more place to leak, with nothing to read it),
  and rotates every 90 days. See `docs/security.md` §3.1.

If a secret ever lands in a commit, the response is: rotate immediately,
scrub via `git filter-repo` only after the key is dead, log it in
`RUNBOOK.md`.

## 6. Error-handling philosophy

**Fail fast** across the whole pipeline.

Rationale: this is batch ELT. Bad data silently flowing through is worse
than a loud crash. Every stage asserts preconditions, raises on violations,
and exits non-zero. The orchestrator catches, retries transient failures,
and alerts on persistent ones.

Specifics:

- **Ingest:** HTTP non-2xx raises. Malformed JSON raises. Zero rows for an
  hour that should have thousands raises.
- **Loads:** schema mismatch between Parquet and BigQuery raises.
- **dbt:** every model has at least one `not_null` and one freshness test.
  Test failure fails the build; downstream models don't run.
- **Dashboard:** a missing mart raises in local dev, degrades gracefully in
  prod (shows "data unavailable" rather than a stack trace to the viewer).

Exception layer: user-facing surfaces (Streamlit) catch and present;
internal layers propagate.

## 7. Resource management convention

Python resources use `with` blocks exclusively. No manual `.close()`.

```python
# Yes
with bigquery.Client() as client:
    client.query(...).result()

# No
client = bigquery.Client()
client.query(...).result()
client.close()  # easy to forget on an exception path
```

Applies to: BigQuery clients, GCS clients, file handles, HTTP sessions
(`requests.Session()`), database connections.

Where a resource needs to span functions, it's passed as an argument from a
caller that owns the `with` block. No module-level globals holding open
resources.

## 8. Testing philosophy

Litmus test for every test: *if I delete one line of my code, does this
test fail?* If not, delete the test.

- **Unit tests** on pure functions: parsing, transforming, filtering.
- **Integration tests** against a BigQuery sandbox project — not mocked.
  Catches schema-and-API mismatches that unit tests miss.
- **dbt tests** on every model: not_null, unique, relationships, custom
  singular tests for business rules.
- **No tests on wiring.** If function A calls function B, that's not a
  test — it's a brittle assertion against current implementation.

Target coverage: not a number. Target: every bug caught in production
spawns a test before the fix merges.

## 9. Commit, branch, and PR conventions

- **Branches:** `<type>/<short-slug>` — e.g. `feat/hourly-ingest`,
  `fix/sqlfluff-trailing-comma`, `chore/bump-dbt-1.9`
- **Commits:** Conventional Commits-ish. `type(scope): subject` where
  scope is a top-level folder. Body explains *why*. Not strict —
  human-readable wins over machine-parseable.
- **PRs:** feature-branch → PR → CI green → self-review (even solo) →
  merge. Squash merge to keep main linear. Branch deleted on merge.
- **PR descriptions:** use the template. Always answer "what could break?"
- **No force-pushes to main.** Ever.
- **During the agentic build-out** ([ADR 0002](docs/adr/0002-agentic-build-out-and-isolated-dev.md) §4):
  PRs target `build/agentic` and are squash-merged there. `main` stays at
  the `baseline-pre-agentic` tag until the build-out is done, then gets
  one PR from `build/agentic`, merged with **"Rebase and merge"** so `main`
  stays linear and keeps every PR's commit.
- **Commits are authored and pushed by the author, as himself** ([ADR 0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md),
  superseding the earlier bot-push arrangement). There is no bot GitHub
  account and no bot Google account. The agent proposes commits and PR
  bodies; the author runs `git push` and clicks the merge button on both
  `build/agentic` and (once) `main`. Every `main` and `build/agentic`
  commit shows Robert as both author and committer.
- **No AI-assistant attribution.** Commits never carry
  `Co-Authored-By: Claude ...` (or any other AI co-author) trailers. Pull
  request descriptions never carry "Generated with Claude Code" or
  similar footers. The author of a commit is Robert Harmon; AI assistance
  used to produce a change is not recorded in version control. This
  overrides any default attribution guidance from Claude Code or similar
  tools.

## 10. Runtime, packaging, and deployment

**No local Docker.** The pipeline is deployed as a container, but the
container is built by Google, not by us.

- **Deploy mode:** `gcloud run jobs deploy --source` for ingest and dbt
  (ADR 0003), `gcloud functions deploy --source` for the kill switch. Cloud Run's
  Buildpacks path. Google reads `pyproject.toml`, builds the image in
  Cloud Build, pushes to Artifact Registry, deploys to Cloud Run. No
  `Dockerfile` in the repo.
- **Local dev tools** (`ruff`, `mypy`, `sqlfluff`, `pre-commit`, `uv`,
  `gh`, `gcloud`, `terraform`) run **natively on the host** — not in
  containers. They need to be fast and IDE-visible; containerizing
  them hurts the dev loop and gains nothing.
- **Project Python dependencies** are managed by `uv`, which creates
  a project-local `.venv/` invisibly. No `pip install` into system
  Python, ever. No manual venv activation.
- **Why no Dockerfile:** Cloud Run accepts source and builds the image
  for us. A hand-written Dockerfile would be maintenance tax (base
  image updates, layer ordering, security scanning) for zero
  functional gain. The portfolio story is still "containerized
  serverless ETL on GCP" because the deployment artifact IS a
  container — we just didn't write the Dockerfile.
- **If we ever need a custom Dockerfile** (unusual base image, native
  dependencies, build-time optimization), that's a new ADR.

Rationale captured here rather than in a separate ADR because it's a
project-wide operating decision, not an architectural trade-off with
alternatives worth preserving.

## 11. Scope boundaries (what oss-pulse is NOT)

Said once, loudly, to resist feature creep:

- Not a streaming pipeline — hourly batch only
- Not a Kubernetes workload — single container, scheduled
- Not multi-cloud — GCP only
- Not multi-source — GH Archive only (until v1 ships cleanly)
- No ML models in v1 — analytics only
- No user auth on the dashboard beyond Streamlit's built-in password
- No PagerDuty-style on-call — Discord webhook alerts are the ceiling

Anything in this list requires its own ADR before scope changes.

---

## Change log

| Date | Change | ADR |
|---|---|---|
| 2026-10-05 | Initial version committed. | — |
| 2026-10-05 | §9: added no-AI-assistant-attribution rule. | — |
| 2026-10-06 | §10 added: no local Docker; deploy via `gcloud run --source`; `uv` for Python deps. Section 10 (scope boundaries) renumbered to §11. | — |
| 2026-11-11 | §1: separated hard spend caps (billing kill switch, query quota, dev table expiration) from notification-only budget alerts. §1/§3/§4: dev and prod split into two billed, capped GCP projects; agents reach dev only, through their own bot identity. | [0002](docs/adr/0002-agentic-build-out-and-isolated-dev.md) |
| 2026-11-18 | §9: one final `build/agentic` → `main` promotion via "Rebase and merge" (no per-milestone promotions); commits stay authored by Robert when the bot pushes (QUESTIONS Q1 answer). | [0002](docs/adr/0002-agentic-build-out-and-isolated-dev.md) |
| 2026-11-18 | §5: dashboard read-only key named as the one key-file exception (Streamlit secrets only, 90-day rotation), replacing "keys live in Secret Manager". | — |
| 2026-11-18 | §10: deploy commands updated for Cloud Run jobs (ADR 0003). | [0003](docs/adr/0003-ingest-and-build-as-cloud-run-jobs.md) |
| 2026-11-20 | §9: no bot accounts; commits are authored and pushed by Robert personally (supersedes the "bot pushes" arrangement from 2026-11-18). | [0004](docs/adr/0004-no-bot-identities-author-in-the-loop.md) |
| 2026-12-01 | §1: dedicated-account rule amended in practice — author's existing Google account is used after Google's phone-number signup limit blocked creating a new one. Project-level isolation preserved. | [0005](docs/adr/0005-personal-google-account.md) |
| 2026-12-07 | §5 and §11: Slack → Discord as the alert destination. Record secret renamed `osp_slack_webhook_url` → `osp_discord_webhook_url`. Transformer function (Cloud Logging → Pub/Sub → Cloud Run → Discord webhook) lands at M7. | [0007](docs/adr/0007-discord-alerts.md) |
