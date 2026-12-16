-- stg_events — contract §4.2.
--
-- Final view semantics: union of raw + backfill, filtered to each
-- hour's latest successful ingest attempt, suppressed → out-of-range →
-- duplicate-dropped (in that order), with `payload_action` extracted
-- once so downstream never scans the full `payload` STRING again.
--
-- **Stub.** This commit emits zero rows of the final column shape so
-- the view compiles, downstream schema contracts are satisfied, and
-- every unit test fails (there's no row to pass through). Impl lands
-- in the green commit per ways_of_working §3.1.

{{ config(materialized='view') }}

select
    cast(null as string) as event_id
    , cast(null as string) as event_type
    , cast(null as int64) as actor_id
    , cast(null as string) as actor_login
    , cast(null as int64) as repo_id
    , cast(null as string) as repo_name
    , cast(null as int64) as org_id
    , cast(null as string) as org_login
    , cast(null as bool) as is_public
    , cast(null as string) as payload
    , cast(null as string) as payload_action
    , cast(null as timestamp) as created_at
    , cast(null as timestamp) as event_hour
    , cast(null as string) as ingest_run_id
    , cast(null as timestamp) as ingested_at
where false
