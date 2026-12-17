-- mart_contributor_concentration — contract §5.5.
-- Daily snapshot per (repo_id, as_of_date). Gini coefficient of
-- PR-opens per actor over trailing 90 days (uncorrected
-- mean-difference formula):
--   G = Σᵢ Σⱼ |xᵢ − xⱼ| / (2 n² x̄)  =  Σ|xᵢ−xⱼ| / (2 n total_opens)
-- Worked case (opens 3, 1): |3-3|+|3-1|+|1-3|+|1-1| = 4;
--   G = 4 / (2 × 2 × 4) = 0.25.
-- Single-opener case short-circuits to `gini = 0` per §5.5.
-- Repos with zero PR-opens in the window don't produce rows.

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

with opens_per_actor as (
    select
        repo_id
        , actor_id
        , count(*) as opens
    from {{ ref('fct_events') }}
    where
        is_pr_opened
        and date(event_hour) between date_sub({{ as_of }}, interval 89 day)
        and {{ as_of }}
    group by repo_id, actor_id
)

, per_repo_stats as (
    select
        repo_id
        , count(*) as n_openers
        , sum(opens) as total_opens
    from opens_per_actor
    group by repo_id
)

, pair_sums as (
    select
        a.repo_id
        , sum(abs(a.opens - b.opens)) as sum_abs_diff
    from opens_per_actor as a
    inner join opens_per_actor as b on a.repo_id = b.repo_id
    group by a.repo_id
)

select
    s.repo_id
    , repos.repo_name
    , {{ as_of }} as as_of_date
    , s.n_openers as distinct_pr_openers_90d
    , s.total_opens as total_prs_opened_90d
    , case
        when s.n_openers = 1 then 0.0
        else safe_divide(p.sum_abs_diff, 2.0 * s.n_openers * s.total_opens)
    end as gini
from per_repo_stats as s
inner join pair_sums as p on s.repo_id = p.repo_id
inner join {{ ref('dim_repos') }} as repos on s.repo_id = repos.repo_id
