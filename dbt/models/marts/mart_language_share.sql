-- mart_language_share — contract §5.4.
-- Per (month, language): count of distinct PR-touching contributors,
-- the month-wide distinct-actor denominator, and share_pct.
--
-- "PR-touching" = any `is_pr_opened` or `is_pr_merged` event.
-- NULL `primary_language` buckets as `'(unknown)'`. Shares across
-- languages can exceed 100% because one actor can touch repos in
-- multiple languages.

{{ config(materialized='table') }}

with pr_events as (
    select
        f.actor_id
        , date_trunc(date(f.event_hour), month) as month
        , coalesce(r.primary_language, '(unknown)') as language
    from {{ ref('fct_events') }} as f
    left join {{ ref('dim_repos') }} as r on f.repo_id = r.repo_id
    where f.is_pr_opened or f.is_pr_merged
)

, per_lang as (
    select
        month
        , language
        , count(distinct actor_id) as distinct_contributors
    from pr_events
    group by month, language
)

, per_month as (
    select
        month
        , count(distinct actor_id) as total_contributors_this_month
    from pr_events
    group by month
)

select
    pl.month
    , pl.language
    , pl.distinct_contributors
    , pm.total_contributors_this_month
    , safe_divide(
        pl.distinct_contributors * 100.0, pm.total_contributors_this_month
    ) as share_pct
from per_lang as pl
inner join per_month as pm on pl.month = pm.month
