-- mart_time_of_day_activity — contract §5.6.
-- Per (language, hour_of_day, event_type_bucket) over trailing 30 days.
-- `event_type_bucket` ∈ {pr_opened, pr_merged, issue_opened, star}.
-- Denominator for pct_of_language_30d is the language's total events in
-- that bucket over the window. NULL language groups as `(unknown)`.
--
-- **Stub.** One canary row; green commit replaces.

{{ config(materialized='table') }}

select
    cast('(unknown)' as string) as language
    , cast(0 as int64) as hour_of_day
    , cast('star' as string) as event_type_bucket
    , cast(0 as int64) as event_count_30d
    , cast(0.0 as float64) as pct_of_language_30d
