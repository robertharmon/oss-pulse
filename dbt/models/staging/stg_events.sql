-- stg_events — contract §4.2.
--
-- Union of `raw_gharchive_events` and its backfill twin (ADR 0003 §3),
-- filtered to each hour's latest successful ingest attempt, then
-- dropping rows by first matching rule (contract §4.2):
--   1. suppressed (actor_id in actor_suppressions OR repo_id in
--      repo_suppressions);
--   2. out of range (`created_at` outside
--      `[2015-01-01, CURRENT_TIMESTAMP() + 1 hour]`, FM-11);
--   3. duplicate (second or later row with an `event_id` already kept
--      for that day, FM-10).
-- `payload_action` is extracted once via `JSON_VALUE(payload, '$.action')`
-- so `fct_events` and the marts don't scan the full `payload` STRING
-- (contract §4.2 final bullet).

{{ config(materialized='view') }}

with raw_union as (
    select
        event_id
        , event_type
        , actor_id
        , actor_login
        , repo_id
        , repo_name
        , org_id
        , org_login
        , is_public
        , payload
        , created_at
        , event_hour
        , ingest_run_id
        , ingested_at
    from {{ source('gharchive', 'raw_gharchive_events') }}
    union all
    select
        event_id
        , event_type
        , actor_id
        , actor_login
        , repo_id
        , repo_name
        , org_id
        , org_login
        , is_public
        , payload
        , created_at
        , event_hour
        , ingest_run_id
        , ingested_at
    from {{ source('gharchive', 'raw_gharchive_events_backfill') }}
)

-- Latest successful attempt per hour — contract §4.2 "Only rows from
-- each hour's latest successful ingest attempt are read". Ties broken
-- by `finished_at desc` so the newest success wins in the (rare) case
-- of two successes on the same hour.
, latest_successful_per_hour as (
    select ingest_run_id
    from {{ source('ingest', 'raw_ingest_audit') }}
    where outcome = 'success'
    qualify
        row_number()
            over (
                partition by event_hour
                -- Secondary order by ingest_run_id so a same-finished_at
                -- tie between two successful attempts for the same hour
                -- (e.g. a schedule and a replay that both complete in
                -- the same TIMESTAMP tick) picks deterministically.
                -- Matters for M-01 (contract §5.9): two identical runs
                -- must produce byte-identical stg_events. ingest_run_id
                -- is not_null + unique on raw_ingest_audit (§4.5), so
                -- it fully orders.
                order by finished_at desc, ingest_run_id desc
            )
        = 1
)

, filtered_to_latest as (
    select r.*
    from raw_union as r
    inner join latest_successful_per_hour as la
        on r.ingest_run_id = la.ingest_run_id
)

-- Rule 1: suppressions. LEFT JOIN + IS NULL so a suppression match
-- drops the row. actor_id and repo_id are both not-null in the
-- source, so the IS NULL filter can't be fooled by a NULL join key.
, suppressed_removed as (
    select f.*
    from filtered_to_latest as f
    left join {{ ref('actor_suppressions') }} as acs
        on f.actor_id = acs.actor_id
    left join {{ ref('repo_suppressions') }} as rps
        on f.repo_id = rps.repo_id
    where acs.actor_id is null and rps.repo_id is null
)

-- Rule 2: out-of-range created_at (FM-11). BETWEEN is inclusive —
-- matches the contract wording. `current_timestamp()` evaluates
-- once per query; cost_model §4.4's ban on it in recurring queries
-- applies to cached table queries, not views where staleness isn't
-- material (the view is re-evaluated per read).
, range_filtered as (
    select *
    from suppressed_removed
    where
        created_at >= timestamp '2015-01-01 00:00:00 UTC'
        and created_at <= current_timestamp() + interval 1 hour
)

-- Rule 3: dedupe (FM-10). Partition by (date(created_at), event_id)
-- rather than (event_hour, event_id) per contract §4.2 — duplicates
-- within a day are dropped even if ingest put them in different
-- hours. ORDER BY ingested_at ASC → the first-ingested row wins.
, deduped as (
    select *
    from range_filtered
    qualify
        row_number()
            over (
                partition by date(created_at), event_id
                order by ingested_at asc
            )
        = 1
)

select
    event_id
    , event_type
    , actor_id
    , actor_login
    , repo_id
    , repo_name
    , org_id
    , org_login
    , is_public
    , payload
    , created_at
    , event_hour
    , ingest_run_id
    , ingested_at
    , json_value(payload, '$.action') as payload_action
from deduped
