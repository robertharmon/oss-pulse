-- mart_trending_repos — contract §5.3.
-- Daily snapshot per (repo_id, as_of_date). Each row carries the
-- repo's 7-day rolling counts of stars / PR opens / PR merges
-- (window ending `as_of_date`, inclusive) and the week-over-week
-- deltas against the 7-day window immediately prior.
--
-- `as_of_date` = `current_date()` at build time (A1 ambiguity flag).
-- Build runs once a day → `insert_overwrite` replaces the day's
-- partition.
--
-- Repos with no events in the 14-day window don't produce rows
-- (daily_counts empty → downstream empty) — A3 ambiguity flag.

{{ config(
    materialized='incremental',
    incremental_strategy='insert_overwrite',
    partition_by={
        'field': 'as_of_date',
        'granularity': 'day',
        'data_type': 'date',
    },
    partition_expiration_days=30,
    on_schema_change='fail',
) }}

{% if var('mart_as_of_date', none) %}
    {% set as_of = "date('" ~ var('mart_as_of_date') ~ "')" %}
{% else %}
    {% set as_of = "current_date()" %}
{% endif %}

with daily_counts as (
    select
        repo_id
        , date(event_hour) as event_date
        , countif(is_star) as stars
        , countif(is_pr_opened) as prs_opened
        , countif(is_pr_merged) as prs_merged
    from {{ ref('fct_events') }}
    where
        date(event_hour) between date_sub({{ as_of }}, interval 13 day) and {{ as_of }}
    group by repo_id, event_date
)

, rolled as (
    select
        repo_id
        , {{ as_of }} as as_of_date
        , sum(case
            when event_date between date_sub({{ as_of }}, interval 6 day) and {{ as_of }}
                then stars
            else 0
        end) as stars_7d
        , sum(case
            when event_date between date_sub({{ as_of }}, interval 6 day) and {{ as_of }}
                then prs_opened
            else 0
        end) as prs_opened_7d
        , sum(case
            when event_date between date_sub({{ as_of }}, interval 6 day) and {{ as_of }}
                then prs_merged
            else 0
        end) as prs_merged_7d
        , sum(case
            when
                event_date between date_sub({{ as_of }}, interval 13 day)
                and date_sub({{ as_of }}, interval 7 day)
                then stars
            else 0
        end) as stars_prior
        , sum(case
            when
                event_date between date_sub({{ as_of }}, interval 13 day)
                and date_sub({{ as_of }}, interval 7 day)
                then prs_opened
            else 0
        end) as prs_opened_prior
        , sum(case
            when
                event_date between date_sub({{ as_of }}, interval 13 day)
                and date_sub({{ as_of }}, interval 7 day)
                then prs_merged
            else 0
        end) as prs_merged_prior
    from daily_counts
    group by repo_id
)

select
    r.repo_id
    , repos.repo_name
    , r.as_of_date
    , r.stars_7d
    , r.prs_opened_7d
    , r.prs_merged_7d
    , r.stars_7d - r.stars_prior as stars_delta_wow
    , r.prs_opened_7d - r.prs_opened_prior as prs_opened_delta_wow
    , r.prs_merged_7d - r.prs_merged_prior as prs_merged_delta_wow
from rolled as r
inner join {{ ref('dim_repos') }} as repos on r.repo_id = repos.repo_id
