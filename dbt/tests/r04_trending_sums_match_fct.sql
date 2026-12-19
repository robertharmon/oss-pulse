-- R-04 (data_contract.md §5.8): for every `as_of_date` built,
--   SUM(stars_7d)       over mart_trending_repos = COUNT(is_star)        in fct_events
--   SUM(prs_opened_7d)  over mart_trending_repos = COUNT(is_pr_opened)   in fct_events
--   SUM(prs_merged_7d)  over mart_trending_repos = COUNT(is_pr_merged)   in fct_events
-- all over the SAME 7-day window ending `as_of_date` (contract §5.3:
-- `as_of_date` and the 6 days before, inclusive).
--
-- Universe: every distinct `as_of_date` present in the mart.

{{ config(tags=['reconciliation', 'R-04']) }}

with mart_sums as (
    select
        as_of_date
        , sum(stars_7d) as sum_stars_7d
        , sum(prs_opened_7d) as sum_prs_opened_7d
        , sum(prs_merged_7d) as sum_prs_merged_7d
    from {{ ref('mart_trending_repos') }}
    group by as_of_date
)

, fct_counts as (
    select
        m.as_of_date
        , countif(f.is_star) as fct_stars
        , countif(f.is_pr_opened) as fct_prs_opened
        , countif(f.is_pr_merged) as fct_prs_merged
    from (select distinct as_of_date from mart_sums) as m
    left join {{ ref('fct_events') }} as f
        on
            date(f.event_hour)
            between date_sub(m.as_of_date, interval 6 day) and m.as_of_date
    group by m.as_of_date
)

select
    ms.as_of_date
    , ms.sum_stars_7d
    , fc.fct_stars
    , ms.sum_prs_opened_7d
    , fc.fct_prs_opened
    , ms.sum_prs_merged_7d
    , fc.fct_prs_merged
from mart_sums as ms
inner join fct_counts as fc on ms.as_of_date = fc.as_of_date
where
    ms.sum_stars_7d != fc.fct_stars
    or ms.sum_prs_opened_7d != fc.fct_prs_opened
    or ms.sum_prs_merged_7d != fc.fct_prs_merged
