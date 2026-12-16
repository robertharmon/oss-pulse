-- stg_actors — contract §4.4.
--
-- One row per unique `actor_id` seen in `stg_events`. `actor_login` lags
-- renames (contract §4.1 note), so we pick the latest-seen login per
-- `actor_id` via `ANY_VALUE(... HAVING MAX)`. `first_seen_at` /
-- `last_seen_at` bracket the staging window.
--
-- Exists so `dim_actors` doesn't scan `raw_gharchive_events` directly
-- (contract §4.4 final sentence).
--
-- **Stub.** Zero rows; green commit replaces with the real aggregate.

{{ config(materialized='view') }}

select
    cast(null as int64) as actor_id
    , cast(null as string) as actor_login
    , cast(null as timestamp) as first_seen_at
    , cast(null as timestamp) as last_seen_at
where false
