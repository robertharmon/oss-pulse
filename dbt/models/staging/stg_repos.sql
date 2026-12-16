-- stg_repos — contract §4.4.
--
-- One row per unique `repo_id` seen in `stg_events`. `repo_name` lags
-- renames (contract §4.1 note on nullable natural keys), so we pick the
-- latest-seen name per `repo_id` via `ANY_VALUE(... HAVING MAX)`.
-- `first_seen_at` / `last_seen_at` bracket the staging window.
--
-- Exists so `dim_repos` doesn't scan `raw_gharchive_events` directly
-- (contract §4.4 final sentence).

-- Materialization inherited from dbt_project.yml's `staging: +materialized: view`.

select
    repo_id
    , any_value(repo_name having max created_at) as repo_name
    , min(created_at) as first_seen_at
    , max(created_at) as last_seen_at
from {{ ref('stg_events') }}
group by repo_id
