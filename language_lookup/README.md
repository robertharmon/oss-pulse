# language_lookup/

The weekly language-lookup Cloud Run job ([ADR 0006](../docs/adr/0006-language-lookup.md)):
fetch each repo's `primary_language` from GitHub's REST API, write it to
`osp_analytics_<env>.repo_primary_language` via load jobs + an atomic swap,
and let `dim_repos` read it as a source (contract §5.7).

Three pieces (roadmap M4 language-lookup sub-bullets):

- **(a)** pure Python package + unit tests (this PR scope: CACHE_SCHEMA,
  response parsing, rate-limit pacing, priority sort, cache-row builder).
- **(b)** BQ swap integration — load jobs to staging, `CREATE OR REPLACE`
  swap, `SELECT DISTINCT` on `fct_events`. Needs dev BigQuery.
- **(c)** Terraform for the Cloud Run job, Scheduler trigger,
  `osp-language-prod` SA and grants, and the `osp_github_token` shell.
  Lands with the rest of M5's Terraform work.

Deployed by `gcloud run jobs deploy osp-language-prod --source`
(DECISIONS §10, no Dockerfile).
