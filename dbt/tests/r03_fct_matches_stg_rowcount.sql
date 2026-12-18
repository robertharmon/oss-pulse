-- R-03 (data_contract.md §5.8): for every `event_hour` in the window,
-- `fct_events` rows = `stg_events` rows. `fct_events` is a 1:1 passthrough
-- of `stg_events` with derived flag columns (§5.1), so the counts must
-- balance per hour.
--
-- Window: last 72 hours of `event_hour` (raw retention, §4.1).

{{ config(tags=['reconciliation', 'R-03']) }}

with stg_per_hour as (
    select
        event_hour
        , count(*) as n_stg
    from {{ ref('stg_events') }}
    where event_hour >= timestamp_sub(current_timestamp(), interval 72 hour)
    group by event_hour
)

, fct_per_hour as (
    select
        event_hour
        , count(*) as n_fct
    from {{ ref('fct_events') }}
    where event_hour >= timestamp_sub(current_timestamp(), interval 72 hour)
    group by event_hour
)

select
    coalesce(s.event_hour, f.event_hour) as event_hour
    , coalesce(s.n_stg, 0) as n_stg
    , coalesce(f.n_fct, 0) as n_fct
from stg_per_hour as s
full outer join fct_per_hour as f on s.event_hour = f.event_hour
where coalesce(s.n_stg, 0) != coalesce(f.n_fct, 0)
