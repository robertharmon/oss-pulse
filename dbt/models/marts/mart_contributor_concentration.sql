-- mart_contributor_concentration — contract §5.5.
-- Daily snapshot per (repo_id, as_of_date). Gini of PR-opens per actor
-- over the trailing 90 days. Worked case (opens 3,1): gini = 0.25
-- (contract §5.5). Partitioned on `as_of_date`, 30-day retention.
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
    , cast(1 as int64) as distinct_pr_openers_90d
    , cast(1 as int64) as total_prs_opened_90d
    , cast(0.0 as float64) as gini
