-- fct_events — contract §5.1.
--
-- One row per event, with event-type-specific BOOL flags extracted
-- from `stg_events`. Not consumed by the dashboard directly, but the
-- four marts build on it.
--
-- Materialization: incremental with insert_overwrite on daily
-- partitions of `event_hour` (contract §5.1); 400-day partition
-- expiration covers the 90-day concentration window and 13 months
-- of the language chart. `full_refresh` is disabled at the project
-- level (cost_model §7) — a scheduled full refresh would scan
-- 400 days.
--
-- **Stub.** Emits one canary row (`event_id='stub-canary'`,
-- `event_type='WatchEvent'` — whitelist, so schema tests pass; all
-- flags FALSE) so unit tests fail against the stub rather than
-- vacuously passing. Green commit replaces with real logic.

{{ config(
    materialized='incremental',
    incremental_strategy='insert_overwrite',
    partition_by={
        'field': 'event_hour',
        'granularity': 'day',
        'data_type': 'timestamp',
    },
    partition_expiration_days=400,
    on_schema_change='fail',
) }}

select
    cast('stub-canary' as string) as event_id
    , cast('WatchEvent' as string) as event_type
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as event_hour
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as created_at
    , cast(0 as int64) as actor_id
    , cast(0 as int64) as repo_id
    , cast(false as bool) as is_star
    , cast(false as bool) as is_pr_opened
    , cast(false as bool) as is_pr_merged
    , cast(false as bool) as is_pr_closed_unmerged
    , cast(false as bool) as is_issue_opened
    , cast(false as bool) as is_issue_closed
    , cast(false as bool) as is_fork
