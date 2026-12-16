-- stg_actors — contract §4.4.
--
-- One row per unique `actor_id` seen in `stg_events`. `actor_login` lags
-- renames (contract §4.1 note), so we pick the latest-seen login per
-- `actor_id` via `ANY_VALUE(... HAVING MAX)`. `first_seen_at` /
-- `last_seen_at` bracket the staging window.
--
-- Exists so `dim_actors` doesn't scan `raw_gharchive_events` directly
-- (contract §4.4 final sentence).

-- Materialization inherited from dbt_project.yml's `staging: +materialized: view`.

select
    actor_id
    , any_value(actor_login having max created_at) as actor_login
    , min(created_at) as first_seen_at
    , max(created_at) as last_seen_at
from {{ ref('stg_events') }}
group by actor_id
