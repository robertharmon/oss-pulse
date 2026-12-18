-- R-06 (data_contract.md §5.8): two invariants on
-- `mart_time_of_day_activity`, combined here as UNION ALL of violation
-- rows.
--
-- (a) For each `event_type_bucket`:
--     SUM(event_count_30d) across the mart
--       = COUNT of that bucket's events in `fct_events` over the same
--         trailing 30-day window ending today.
--     Bucket predicates on fct_events (contract §5.1 / §5.6):
--       pr_opened    → is_pr_opened
--       pr_merged    → is_pr_merged
--       issue_opened → is_issue_opened
--       star         → is_star
--
-- (b) For each (language, event_type_bucket): `pct_of_language_30d`
--     across the 24 hours sums to 100 (± 0.01). A (language, bucket)
--     with zero events emits no rows, so an "sums to 0" case doesn't
--     show up — only (language, bucket) combos that appear in the mart
--     are checked.
--
-- Window: trailing 30 days ending current_date() (contract §5.6 +
-- §5.3 inclusive-window convention — today and the 29 days before).

{{ config(tags=['reconciliation', 'R-06']) }}

-- (a) Per-bucket sum vs fct count.
with mart_bucket_sums as (
    select
        event_type_bucket
        , sum(event_count_30d) as sum_count_30d
    from {{ ref('mart_time_of_day_activity') }}
    group by event_type_bucket
)

, fct_bucket_counts as (
    select
        'pr_opened' as event_type_bucket
        , countif(is_pr_opened) as fct_count
    from {{ ref('fct_events') }}
    where
        date(event_hour)
        between date_sub(current_date(), interval 29 day) and current_date()
    union all
    select
        'pr_merged' as event_type_bucket
        , countif(is_pr_merged) as fct_count
    from {{ ref('fct_events') }}
    where
        date(event_hour)
        between date_sub(current_date(), interval 29 day) and current_date()
    union all
    select
        'issue_opened' as event_type_bucket
        , countif(is_issue_opened) as fct_count
    from {{ ref('fct_events') }}
    where
        date(event_hour)
        between date_sub(current_date(), interval 29 day) and current_date()
    union all
    select
        'star' as event_type_bucket
        , countif(is_star) as fct_count
    from {{ ref('fct_events') }}
    where
        date(event_hour)
        between date_sub(current_date(), interval 29 day) and current_date()
)

, bucket_violations as (
    select
        'bucket_sum_mismatch' as violation_kind
        , coalesce(m.event_type_bucket, f.event_type_bucket) as k1
        , cast(null as string) as k2
        , coalesce(m.sum_count_30d, 0) as mart_value
        , coalesce(f.fct_count, 0) as expected_value
    from mart_bucket_sums as m
    full outer join fct_bucket_counts as f
        on m.event_type_bucket = f.event_type_bucket
    where coalesce(m.sum_count_30d, 0) != coalesce(f.fct_count, 0)
)

-- (b) Per (language, bucket), pct_of_language_30d across 24 hours
-- sums to 100 ± 0.01.
, pct_sums as (
    select
        language
        , event_type_bucket
        , sum(pct_of_language_30d) as pct_sum
    from {{ ref('mart_time_of_day_activity') }}
    group by language, event_type_bucket
)

, pct_violations as (
    select
        'pct_sum_not_100' as violation_kind
        , language as k1
        , event_type_bucket as k2
        , pct_sum as mart_value
        , 100.0 as expected_value
    from pct_sums
    where abs(pct_sum - 100.0) > 0.01
)

select *
from bucket_violations
union all
select *
from pct_violations
