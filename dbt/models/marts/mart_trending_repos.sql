-- mart_trending_repos — contract §5.3.
-- Daily snapshot per (repo_id, as_of_date). Partitioned on `as_of_date`,
-- 30-day retention, insert_overwrite incremental. Each row carries the
-- repo's 7-day rolling star/PR counts and the week-over-week deltas.
--
-- **Stub.** One canary row; green commit replaces.

{{ config(
    materialized='incremental',
    incremental_strategy='insert_overwrite',
    partition_by={
        'field': 'as_of_date',
        'granularity': 'day',
        'data_type': 'date',
    },
    partition_expiration_days=30,
    on_schema_change='fail',
) }}

select
    cast(0 as int64) as repo_id
    , cast('stub/canary' as string) as repo_name
    , cast(date '2026-12-16' as date) as as_of_date
    , cast(0 as int64) as stars_7d
    , cast(0 as int64) as prs_opened_7d
    , cast(0 as int64) as prs_merged_7d
    , cast(0 as int64) as stars_delta_wow
    , cast(0 as int64) as prs_opened_delta_wow
    , cast(0 as int64) as prs_merged_delta_wow
