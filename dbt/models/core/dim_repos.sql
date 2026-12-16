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
--
-- **Stub.** One canary row (`repo_id=0`, pass-through nulls) so
-- schema tests pass while all unit tests fail against it.

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='repo_id',
) }}

select
    cast(0 as int64) as repo_id
    , cast('stub/canary' as string) as repo_name
    , cast(null as string) as primary_language
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as first_seen_at
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as last_seen_at
