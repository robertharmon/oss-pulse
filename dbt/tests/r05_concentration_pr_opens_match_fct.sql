-- R-05 (data_contract.md §5.8): for every `as_of_date` built,
--   SUM(total_prs_opened_90d) over mart_contributor_concentration
--     = COUNT(is_pr_opened) in fct_events
-- over the SAME 90-day window ending `as_of_date` (`as_of_date` and
-- the 89 days before, inclusive — contract §5.5 + §5.3 inclusive-
-- window convention).

{{ config(tags=['reconciliation', 'R-05']) }}

with mart_sums as (
    select
        as_of_date
        , sum(total_prs_opened_90d) as sum_prs_opened_90d
    from {{ ref('mart_contributor_concentration') }}
    group by as_of_date
)

, fct_counts as (
    select
        m.as_of_date
        , countif(f.is_pr_opened) as fct_prs_opened_90d
    from (select distinct as_of_date from mart_sums) as m
    left join {{ ref('fct_events') }} as f
        on
            date(f.event_hour)
            between date_sub(m.as_of_date, interval 89 day) and m.as_of_date
    group by m.as_of_date
)

select
    ms.as_of_date
    , ms.sum_prs_opened_90d
    , fc.fct_prs_opened_90d
from mart_sums as ms
inner join fct_counts as fc on ms.as_of_date = fc.as_of_date
where ms.sum_prs_opened_90d != fc.fct_prs_opened_90d
