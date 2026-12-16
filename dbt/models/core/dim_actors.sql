-- dim_actors — contract §5.2.
--
-- One row per `actor_id`. All columns pass through from `stg_actors`;
-- no external enrichment analogous to `dim_repos.primary_language`.
--
-- Materialization: incremental merge on `actor_id`, `full_refresh:
-- false` — same rationale as `dim_repos`. Merge keeps actors that
-- have fallen out of the staging window alive in the dim.

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='actor_id',
) }}

select
    actor_id
    , actor_login
    , first_seen_at
    , last_seen_at
from {{ ref('stg_actors') }}
