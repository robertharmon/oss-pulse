-- R-01 (data_contract.md §5.8): for the latest successful attempt of
-- every hour in the window, `lines_read = parquet_rows = rows_loaded`
-- and all three equal the count of `raw_gharchive_events` rows carrying
-- that `ingest_run_id`. Earlier attempts' rows have been overwritten
-- by WRITE_TRUNCATE (§4.1), so they aren't checked.
--
-- Window: event_hour within the last 72 hours (matches raw retention,
-- §4.1). Empty dev tables → zero violation rows (trivially pass).

{{ config(tags=['reconciliation', 'R-01']) }}

with latest_success as (
    select
        ingest_run_id
        , event_hour
        , lines_read
        , parquet_rows
        , rows_loaded
    from {{ source('ingest', 'raw_ingest_audit') }}
    where
        outcome = 'success'
        and event_hour >= timestamp_sub(current_timestamp(), interval 72 hour)
    qualify
        row_number()
            over (
                partition by event_hour
                order by finished_at desc, ingest_run_id desc
            )
        = 1
)

, raw_counts as (
    select
        ingest_run_id
        , count(*) as raw_row_count
    from {{ source('gharchive', 'raw_gharchive_events') }}
    where event_hour >= timestamp_sub(current_timestamp(), interval 72 hour)
    group by ingest_run_id
)

select
    ls.ingest_run_id
    , ls.event_hour
    , ls.lines_read
    , ls.parquet_rows
    , ls.rows_loaded
    , coalesce(r.raw_row_count, 0) as raw_row_count
from latest_success as ls
left join raw_counts as r on ls.ingest_run_id = r.ingest_run_id
where
    ls.lines_read is null
    or ls.parquet_rows is null
    or ls.rows_loaded is null
    or ls.lines_read != ls.parquet_rows
    or ls.parquet_rows != ls.rows_loaded
    or ls.rows_loaded != coalesce(r.raw_row_count, 0)
