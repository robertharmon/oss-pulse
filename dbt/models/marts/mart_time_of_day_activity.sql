-- mart_time_of_day_activity — contract §5.6.
-- Per (language, hour_of_day, event_type_bucket) over trailing 30 days.
-- Buckets: pr_opened, pr_merged, issue_opened, star. `event_type_bucket`
-- is the first fct_events flag that's true, in declared order (an event
-- only has one flag TRUE per contract §5.1, so this `case` doesn't
-- collide). Denominator for `pct_of_language_30d` is per-(language,
-- bucket) — a single language's shares across hours sum to 100% per
-- bucket.
--
-- NULL `primary_language` buckets as `'(unknown)'`.

{{ config(materialized='table') }}

{% if var('mart_as_of_date', none) %}
    {% set as_of = "date('" ~ var('mart_as_of_date') ~ "')" %}
{% else %}
    {% set as_of = "current_date()" %}
{% endif %}

with bucketed as (
    select
        extract(hour from f.event_hour) as hour_of_day
        , coalesce(r.primary_language, '(unknown)') as language
        , case
            when f.is_pr_opened then 'pr_opened'
            when f.is_pr_merged then 'pr_merged'
            when f.is_issue_opened then 'issue_opened'
            when f.is_star then 'star'
        end as event_type_bucket
    from {{ ref('fct_events') }} as f
    left join {{ ref('dim_repos') }} as r on f.repo_id = r.repo_id
    where
        (f.is_pr_opened or f.is_pr_merged or f.is_issue_opened or f.is_star)
        and date(f.event_hour) between date_sub({{ as_of }}, interval 29 day)
        and {{ as_of }}
)

, counts as (
    select
        language
        , hour_of_day
        , event_type_bucket
        , count(*) as event_count_30d
    from bucketed
    group by language, hour_of_day, event_type_bucket
)

, totals as (
    select
        language
        , event_type_bucket
        , sum(event_count_30d) as lang_bucket_total
    from counts
    group by language, event_type_bucket
)

select
    c.language
    , c.hour_of_day
    , c.event_type_bucket
    , c.event_count_30d
    , safe_divide(c.event_count_30d * 100.0, t.lang_bucket_total) as pct_of_language_30d
from counts as c
inner join totals as t
    on
        c.language = t.language
        and c.event_type_bucket = t.event_type_bucket
