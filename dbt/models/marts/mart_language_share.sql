-- mart_language_share — contract §5.4.
-- Per (month, language): count of distinct PR-touching contributors, the
-- month-wide denominator, and share_pct = distinct / total * 100.
-- NULL primary_language groups as `(unknown)`. Share-sums per month can
-- exceed 100% because an actor can touch multiple languages.
--
-- **Stub.** One canary row; green commit replaces.

{{ config(materialized='table') }}

select
    cast(date '2026-12-01' as date) as month
    , cast('(unknown)' as string) as language
    , cast(0 as int64) as distinct_contributors
    , cast(0 as int64) as total_contributors_this_month
    , cast(0.0 as float64) as share_pct
