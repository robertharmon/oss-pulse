-- stg_events — contract §4.2.
--
-- Final view semantics: union of raw + backfill, filtered to each
-- hour's latest successful ingest attempt, suppressed → out-of-range →
-- duplicate-dropped (in that order), with `payload_action` extracted
-- once so downstream never scans the full `payload` STRING again.
--
-- **Stub.** Emits a single canary row (`event_id='stub-canary'`,
-- `event_type='WatchEvent'` — on the §4.3 whitelist, so schema tests
-- pass) that satisfies `not_null` + `unique` + `accepted_values` on
-- this commit while forcing every unit test in `_unit_tests.yml` to
-- fail: the five "expect empty" tests see one row instead of zero;
-- the four "expect one specific row" tests see the canary instead
-- of their expected values. Green commit replaces this with the
-- real union + latest-attempt join + suppressions filter + range
-- filter + dedupe + JSON_VALUE extract.

{{ config(materialized='view') }}

select
    cast('stub-canary' as string) as event_id
    , cast('WatchEvent' as string) as event_type
    , cast(0 as int64) as actor_id
    , cast(null as string) as actor_login
    , cast(0 as int64) as repo_id
    , cast(null as string) as repo_name
    , cast(null as int64) as org_id
    , cast(null as string) as org_login
    , cast(true as bool) as is_public
    , cast('{}' as string) as payload
    , cast(null as string) as payload_action
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as created_at
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as event_hour
    , cast('stub-canary-run' as string) as ingest_run_id
    , cast(timestamp '2026-12-16 12:00:00 UTC' as timestamp) as ingested_at
