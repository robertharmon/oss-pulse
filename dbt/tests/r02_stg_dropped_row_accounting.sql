-- R-02 (data_contract.md §5.8): for every `event_hour` in the window,
-- the raw rows of the hour's latest successful attempt =
--     `stg_events` rows + suppressed + out-of-range + duplicates
-- where every dropped row is counted once under the FIRST rule it met,
-- in order (§4.2):
--   1. suppression (actor_id in actor_suppressions OR repo_id in
--      repo_suppressions)
--   2. out of range (`created_at` outside [2015-01-01, now + 1h])
--   3. duplicate (second-or-later copy of an event_id within its day;
--      FM-09 keeps copies inside one hour so counting per hour matches)
--
-- Window: last 72 hours of `event_hour` (raw retention, §4.1).

{{ config(tags=['reconciliation']) }}

with latest_success as (
    select
        ingest_run_id
        , event_hour
    from {{ source('ingest', 'raw_ingest_audit') }}
    where
        outcome = 'success'
        and event_hour >= timestamp_sub(current_timestamp(), interval 72 hour)
    qualify
        row_number()
            over (
                partition by event_hour
                order by finished_at desc, ingest_run_id desc
            )
        = 1
)

-- Raw rows that belong to the hour's latest successful attempt, from
-- both the main table and the backfill twin (matches stg_events's
-- union in §4.2).
, raw_latest as (
    select
        r.event_id
        , r.actor_id
        , r.repo_id
        , r.created_at
        , r.event_hour
        , r.ingested_at
    from {{ source('gharchive', 'raw_gharchive_events') }} as r
    inner join latest_success as ls on r.ingest_run_id = ls.ingest_run_id
    union all
    select
        r.event_id
        , r.actor_id
        , r.repo_id
        , r.created_at
        , r.event_hour
        , r.ingested_at
    from {{ source('gharchive', 'raw_gharchive_events_backfill') }} as r
    inner join latest_success as ls on r.ingest_run_id = ls.ingest_run_id
)

-- Classify each raw row by the FIRST rule it meets.
, classified as (
    select
        raw_latest.event_id
        , raw_latest.event_hour
        , raw_latest.created_at
        , raw_latest.ingested_at
        , case
            when acs.actor_id is not null or rps.repo_id is not null then 'suppressed'
            when
                raw_latest.created_at < timestamp '2015-01-01 00:00:00 UTC'
                or raw_latest.created_at > current_timestamp() + interval 1 hour
                then 'out_of_range'
            else 'kept_or_dup'
        end as rule_hit
    from raw_latest
    left join {{ ref('actor_suppressions') }} as acs
        on raw_latest.actor_id = acs.actor_id
    left join {{ ref('repo_suppressions') }} as rps
        on raw_latest.repo_id = rps.repo_id
)

-- Among rows that cleared rules 1 and 2, the first copy per
-- (date(created_at), event_id) is `kept`; the rest are `duplicate`.
-- Matches stg_events.sql's dedupe partition + ordering.
, with_dup_flag as (
    select
        event_hour
        , case
            when rule_hit != 'kept_or_dup' then rule_hit
            when
                row_number()
                    over (
                        partition by date(created_at), event_id
                        order by ingested_at asc
                    )
                = 1
                then 'kept'
            else 'duplicate'
        end as bucket
    from classified
)

, per_hour as (
    select
        event_hour
        , countif(bucket = 'suppressed') as n_suppressed
        , countif(bucket = 'out_of_range') as n_out_of_range
        , countif(bucket = 'duplicate') as n_duplicates
        , countif(bucket = 'kept') as n_kept
        , count(*) as n_raw
    from with_dup_flag
    group by event_hour
)

, stg_per_hour as (
    select
        event_hour
        , count(*) as n_stg
    from {{ ref('stg_events') }}
    where event_hour >= timestamp_sub(current_timestamp(), interval 72 hour)
    group by event_hour
)

select
    p.event_hour
    , p.n_raw
    , p.n_suppressed
    , p.n_out_of_range
    , p.n_duplicates
    , p.n_kept
    , coalesce(s.n_stg, 0) as n_stg
from per_hour as p
left join stg_per_hour as s on p.event_hour = s.event_hour
where
    p.n_raw
    != coalesce(s.n_stg, 0) + p.n_suppressed + p.n_out_of_range + p.n_duplicates
