-- stg_repos — contract §4.4.
--
-- One row per unique `repo_id` seen in `stg_events`. `repo_name` lags
-- renames (contract §4.1 note on nullable natural keys), so we pick the
-- latest-seen name per `repo_id` via `ANY_VALUE(... HAVING MAX)`.
-- `first_seen_at` / `last_seen_at` bracket the staging window.
--
-- Exists so `dim_repos` doesn't scan `raw_gharchive_events` directly
-- (contract §4.4 final sentence).
--
-- **Stub.** Zero rows; green commit replaces with the real aggregate.

{{ config(materialized='view') }}

select
    cast(null as int64) as repo_id
    , cast(null as string) as repo_name
    , cast(null as timestamp) as first_seen_at
    , cast(null as timestamp) as last_seen_at
where false
