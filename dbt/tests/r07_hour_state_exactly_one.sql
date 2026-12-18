-- R-07 (data_contract.md §5.8): every hour in the window — and every
-- hour from the last 24 — is in EXACTLY ONE of these states:
--   succeeded: has at least one `outcome = 'success'` row in audit.
--   given up : no success AND >= 3 `outcome = 'failed'` attempts (any
--              trigger) since the hour's last success. With no prior
--              success, "since last success" = all failed attempts.
--   pending  : no success AND fewer than 3 failed attempts AND the hour
--              is younger than 3 hours (now - event_hour < 3 hours).
-- An hour in ZERO states (silently missing) or MULTIPLE states fails.
--
-- Universe: distinct `event_hour` values appearing in `raw_ingest_audit`
-- within the last 72 hours, plus any hour within the last 24 hours (the
-- "last 24" check in §5.8). Empty audit → no rows → trivially pass.

{{ config(tags=['reconciliation', 'R-07']) }}

with window_hours as (
    select distinct event_hour
    from {{ source('ingest', 'raw_ingest_audit') }}
    where event_hour >= timestamp_sub(current_timestamp(), interval 72 hour)
)

-- Per-hour aggregates from the audit table.
, per_hour as (
    select
        a.event_hour
        , countif(a.outcome = 'success') as n_success
        , countif(a.outcome = 'failed') as n_failed
        , count(*) as n_attempts
        -- For "failed attempts since last success": max finished_at of a
        -- success (null if none), used to filter failed attempts.
        , max(case when a.outcome = 'success' then a.finished_at end)
            as last_success_finished_at
    from {{ source('ingest', 'raw_ingest_audit') }} as a
    inner join window_hours as w on a.event_hour = w.event_hour
    group by a.event_hour
)

, failed_since_last_success as (
    select
        a.event_hour
        , count(*) as n_failed_since_last_success
    from {{ source('ingest', 'raw_ingest_audit') }} as a
    inner join per_hour as p on a.event_hour = p.event_hour
    where
        a.outcome = 'failed'
        and (
            p.last_success_finished_at is null
            or a.finished_at > p.last_success_finished_at
        )
    group by a.event_hour
)

, classified as (
    select
        p.event_hour
        , p.n_success > 0 as is_succeeded
        , (
            p.n_success = 0
            and coalesce(f.n_failed_since_last_success, 0) >= 3
        ) as is_given_up
        , (
            p.n_success = 0
            and coalesce(f.n_failed_since_last_success, 0) < 3
            and timestamp_diff(current_timestamp(), p.event_hour, hour) < 3
        ) as is_pending
    from per_hour as p
    left join failed_since_last_success as f on p.event_hour = f.event_hour
)

select
    event_hour
    , is_succeeded
    , is_given_up
    , is_pending
    , cast(is_succeeded as int64)
    + cast(is_given_up as int64)
    + cast(is_pending as int64) as states_matched
from classified
where
    cast(is_succeeded as int64)
    + cast(is_given_up as int64)
    + cast(is_pending as int64)
    != 1
