-- dim_repos — contract §5.2.
--
-- One row per `repo_id`. `repo_name` + bracket come from `stg_repos`;
-- `primary_language` from the `repo_primary_language` cache that
-- osp-language-prod writes weekly (contract §5.7, ADR 0006). A repo
-- without a cache row keeps `primary_language = NULL` ("unknown"
-- category downstream).
--
-- Materialization: incremental merge on `repo_id`, `full_refresh:
-- false` at the folder level — `fct_events` has no `repo_name`, so a
-- lost dim can only be rebuilt by backfilling raw. Merge preserves
-- dim rows for repos that have fallen out of the staging window.

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='repo_id',
) }}

select
    r.repo_id
    , r.repo_name
    , lang.primary_language
    , r.first_seen_at
    , r.last_seen_at
from {{ ref('stg_repos') }} as r
left join {{ source('analytics', 'repo_primary_language') }} as lang
    on r.repo_id = lang.repo_id
