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
-- **No is_incremental() filter yet.** The daily build's "yesterday +
-- up to 4 catch-up days" selection (ADR 0003 §3) is wired by a var
-- in a follow-up PR; until then every build scans all of stg_events
-- (empty in dev CI; tiny volumes in early prod). Captured in OPEN_LOOPS.
--
-- Null handling: `event_type` is REQUIRED in `stg_events` (contract
-- §4.1 + §4.2), so `event_type = <literal>` is always TRUE or FALSE.
-- `payload_action` is nullable, so `AND payload_action = <literal>`
-- can evaluate to NULL — each PR/Issue flag wraps the AND in
-- `COALESCE(..., FALSE)` so a null action lands as FALSE (not NULL).
-- Matches the "BOOL + one-flag-TRUE-per-row" contract reading;
-- spec ambiguity A1 (from `_unit_tests.yml`) tracks the question
-- of whether contract §5.1 wants to spell this out.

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
    event_id
    , event_type
    , event_hour
    , created_at
    , actor_id
    , repo_id
    , event_type = 'WatchEvent' as is_star
    , coalesce(
        event_type = 'PullRequestEvent' and payload_action = 'opened', false
    ) as is_pr_opened
    , coalesce(
        event_type = 'PullRequestEvent' and payload_action = 'merged', false
    ) as is_pr_merged
    , coalesce(
        event_type = 'PullRequestEvent' and payload_action = 'closed', false
    ) as is_pr_closed_unmerged
    , coalesce(
        event_type = 'IssuesEvent' and payload_action = 'opened', false
    ) as is_issue_opened
    , coalesce(
        event_type = 'IssuesEvent' and payload_action = 'closed', false
    ) as is_issue_closed
    , event_type = 'ForkEvent' as is_fork
from {{ ref('stg_events') }}
