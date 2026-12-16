-- dim_actors — contract §5.2.
--
-- One row per `actor_id`. All columns pass through from `stg_actors`;
-- no external enrichment analogous to `dim_repos.primary_language`.
--
-- Materialization: incremental merge on `actor_id`, `full_refresh:
-- false` — same rationale as `dim_repos`. Merge keeps actors that
-- have fallen out of the staging window alive in the dim.
--
-- **Stub.** One canary row so schema tests pass; unit tests fail.

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='actor_id',
) }}

select
    cast(0 as int64) as actor_id
    , cast('stub-canary' as string) as actor_login
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as first_seen_at
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as last_seen_at
