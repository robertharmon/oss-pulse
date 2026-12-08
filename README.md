# oss-pulse

An hourly ELT pipeline over public GitHub activity data, built as a data
engineering portfolio project. Every hour it pulls the previous hour of
[GH Archive](https://www.gharchive.org/) events into Google Cloud
Storage, loads them to BigQuery, transforms them with dbt into four
analytical marts, and serves the results through a Streamlit dashboard.

**Live dashboard:** _(deployed at cutover; URL will appear here)_

---

## The questions it answers

The pipeline exists to serve four analytical questions. Each becomes
one `mart_*` table and one chart on the dashboard.

1. **Trending repos this week** — repos with the largest week-over-week
   increase in stars, PRs opened, or PRs merged.
2. **Language contributor share, month over month** — percentage of
   unique contributors (actors who opened or merged a PR) touching each
   language.
3. **Contributor concentration per repo** — Gini coefficient of PRs
   opened per actor. Is a repo's work proposed by one person or many?
4. **Time-of-day activity patterns** — distribution of PRs opened, PRs
   merged, issues opened and stars by hour, split by primary language
   (a rough geography proxy).

GH Archive's current public feed carries no push events (`PushEvent`),
so no question is phrased in terms of commits or pushes. Details in
[`docs/data_contract.md`](docs/data_contract.md) §4.3 and §5.

## How data gets from GH Archive to a chart

End-to-end, one hour at a time:

1. **Scheduler** (Cloud Scheduler, hourly at `:05`) invokes a Cloud Run
   job that fetches the previous hour's gzipped JSON file from GH
   Archive.
2. **Ingest** validates the JSON, transforms it to Parquet with a stable
   schema ([`docs/data_contract.md`](docs/data_contract.md) §5.1), and
   uploads it to `gs://osp-raw-events-prod/hour=YYYY-MM-DDTHH/`.
3. **Load** into BigQuery: the Parquet file becomes one partition of
   `osp_raw_prod.raw_gharchive_events`. An audit row lands in
   `raw_ingest_audit` (contract §5.2) recording `lines_read`,
   `parquet_rows`, `rows_loaded` for reconciliation.
4. **Transform** (daily dbt build at `01:30 UTC`): staging → core →
   marts, with `insert_overwrite` incrementals keyed on partition date.
   Four `mart_*` tables emerge, one per README question.
5. **Serve** (Streamlit dashboard): each chart reads its mart once per
   hour (`@st.cache_data(ttl=3600)`), renders with Plotly, handles a
   missing mart with a `data unavailable` warning instead of a crash.

Full architecture diagram, per-component responsibilities, and
end-to-end trace of one `WatchEvent` in
[`docs/architecture.md`](docs/architecture.md).

## How correctness is checked

Multiple independent layers, each catching a different failure mode:

- **Great Expectations suites inside ingest** validate every raw batch
  before upload. Twenty failure modes defined in
  [`docs/data_contract.md`](docs/data_contract.md) §4, each with a
  stable ID and a test.
- **Reconciliation.** Every hour, `lines_read = parquet_rows =
  rows_loaded` is asserted; a mismatch halts the pipeline and alerts.
- **dbt tests** (schema + singular) run on every build. Seven balancing
  counts and seven metamorphic relations, each with a stable ID.
- **CI gates on every PR:** ruff, mypy strict, sqlfluff, pytest (unit +
  integration), red-proof (tests must fail against stubs before passing
  on impl), commit-paths (test and non-test code can't share a commit),
  failure-mode coverage (every contract FM-ID has a test), executable-docs
  (every tagged bash block in docs parses or runs).
- **Adversarial test corpus** in `tests/adversarial/` — hand-crafted
  malformed inputs targeting specific failure-mode IDs. Grown at each
  end-of-milestone red-team round
  ([`docs/ways_of_working.md`](docs/ways_of_working.md) §4).
- **One-month cost ceiling.** v1's definition of done includes "one full
  calendar month's invoice is $0.00–0.50 for both projects together."
  Spend is a correctness signal: a runaway query bills non-zero
  ([`docs/cost_model.md`](docs/cost_model.md)).

## Stack

Warehouse-centered, SQL-heavy, cloud-serverless:

| Layer                 | Choice                                      |
| --------------------- | ------------------------------------------- |
| Cloud warehouse       | BigQuery                                    |
| Object storage        | Google Cloud Storage                        |
| Transformation        | dbt-core + dbt-bigquery                     |
| Compute               | Cloud Run jobs (ingest, dbt, language lookup) |
| Scheduling            | Cloud Scheduler                             |
| Infrastructure-as-code | Terraform                                  |
| CI / CD               | GitHub Actions + Workload Identity Federation |
| Data quality          | Great Expectations (ingest) + dbt tests    |
| Alerting              | Cloud Monitoring → Pub/Sub → Discord webhook |
| Dashboard             | Streamlit + Plotly + pandas-gbq            |
| Language              | Python 3.11 managed by `uv`                |

Full rationale in [`docs/adr/0001-tech-stack.md`](docs/adr/0001-tech-stack.md).

## Scope boundaries

In brief: hourly batch only (no streaming), single cloud (GCP), single
source (GH Archive), no ML models, no PagerDuty-grade on-call. Anything
beyond this list requires an ADR before scope changes. Full list in
[`DECISIONS.md`](DECISIONS.md) §11.

## Status

**Code-complete; cutover pending.** Every component is built and
tested; prod resources exist in Terraform but haven't been applied.
See [`docs/roadmap.md`](docs/roadmap.md) for the v1 definition of done
and [`docs/cutover_runbook.md`](docs/cutover_runbook.md) for the step-by-step
cutover plan.

## Running locally

**Dashboard against fixtures** (no cloud credentials needed):

```bash
uv sync
uv run streamlit run dashboard/app.py
```

Opens at `http://localhost:8501`. Defaults to `OSP_DASHBOARD_MODE=mock`,
reading fixture CSVs in `dashboard/fixtures/`. Set
`OSP_DASHBOARD_MODE=live` with `OSP_PROJECT` and `OSP_DATASET` to read
BigQuery instead (needs ADC + the relevant roles).

**Tests:**

```bash
uv sync
uv run pytest
```

**Terraform plan** (dev project; needs `gcloud auth application-default login`):

```bash
cd terraform
terraform init
terraform plan -var-file=dev.tfvars
```

## Repository map

Each code folder has a short README naming what belongs in it.

```
oss-pulse/
├── README.md, SECURITY.md     ← this file; how to report a security problem
├── CLAUDE.md                  ← Claude Code session-startup instructions
├── DECISIONS.md               ← locked operating decisions
├── CONVENTIONS.md             ← naming, Python/SQL style, PRs, comments
├── FOUNDATION_BACKLOG.md      ← foundation work (Phase A done; B–D mostly done)
├── OPEN_LOOPS.md, QUESTIONS.md← small chores; questions for the author
├── ingest/                    ← hourly ingest service (GH Archive → GCS → raw)
├── dbt/                       ← dbt project and the daily build service
├── dashboard/                 ← Streamlit app
├── language_lookup/           ← per-repo primary-language resolver
├── alerting_router/           ← Cloud Monitoring → Discord transformer
├── killswitch/                ← billing kill-switch function
├── terraform/                 ← GCP infrastructure as code
├── scripts/                   ← CI verifier scripts
├── tests/                     ← Python tests, fixtures, expected outputs
├── .github/                   ← CI workflows, PR template, CODEOWNERS
├── documentation/             ← per-session docs + decision log
└── docs/
    ├── roadmap.md             ← milestones to v1 (the tracker)
    ├── ways_of_working.md     ← roles, definition of done, when to ask
    ├── architecture.md        ← system diagram + end-to-end record trace
    ├── data_contract.md       ← tables, failure modes, balancing counts
    ├── access_matrix.md       ← who/what can access each resource
    ├── security.md            ← credentials, data classes, disclosure
    ├── cost_model.md          ← cadence, retention, quotas, spend
    ├── author_setup.md        ← accounts and settings only the author creates
    ├── cutover_runbook.md     ← build/agentic → prod, step by step
    └── adr/                   ← Architecture Decision Records
```

## Portfolio context

This repo is one half of a two-project portfolio. The sibling
[color-analytics][color-analytics] is image-processing-heavy — Python,
Postgres, GPU-accelerated compute. oss-pulse is deliberately the
opposite shape, exercising the modern cloud data stack end-to-end.
Together they demonstrate work across both ends of the data-engineering
spectrum.

[color-analytics]: ../../Codebase_ColorAnalytics

## License

TBD. Will be added before the repo is made public.
