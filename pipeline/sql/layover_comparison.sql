-- Compares two layovers after the same inbound flight by how often comparable
-- past arrivals would have left less than the traveler's buffer before the
-- next scheduled departure.
--
--   remaining minutes = layover - arrival delay
--   below buffer      = remaining minutes < buffer  (exactly equal is not below)
--
-- Both layovers share one cohort and so one eligible denominator; only the
-- layover differs. Returns one row per layover even when the cohort is empty,
-- with a null share (unavailable, not 0%).

with

params as (
    select
        'RDU' as origin_airport,
        'ATL' as dest_airport,
        date '2025-01-01' as start_date,
        date '2025-01-31' as end_date,
        800 as arrival_window_start_hhmm,  -- inclusive
        1000 as arrival_window_end_hhmm,  -- exclusive
        25 as buffer_minutes
),

layover_options as (
    select layover_minutes
    from (values (45), (90)) as layovers (layover_minutes)
),

-- Each leg gets exactly one status. Cancelled and diverted legs have no delay
-- either, so they're checked first to keep them out of missing_delay.
cohort as (
    select
        stg_flights.arr_delay_minutes,
        case
            when stg_flights.is_cancelled then 'cancelled'
            when stg_flights.is_diverted then 'diverted'
            when stg_flights.arr_delay_minutes is null then 'missing_delay'
            else 'eligible'
        end as arrival_status
    from stg_flights
    cross join params
    where
        stg_flights.origin_airport = params.origin_airport
        and stg_flights.dest_airport = params.dest_airport
        and stg_flights.flight_date between params.start_date and params.end_date
        and stg_flights.scheduled_arrival_hhmm >= params.arrival_window_start_hhmm
        and stg_flights.scheduled_arrival_hhmm < params.arrival_window_end_hhmm
),

cohort_summary as (
    select
        count(*) as cohort_size,
        count(*) filter (where arrival_status = 'eligible') as eligible_arrivals,
        count(*) filter (where arrival_status = 'cancelled') as cancelled_count,
        count(*) filter (where arrival_status = 'diverted') as diverted_count,
        count(*) filter (where arrival_status = 'missing_delay') as missing_delay_count
    from cohort
),

-- Left join from the options so both rows survive an empty cohort.
below_buffer as (
    select
        layover_options.layover_minutes,
        count(cohort.arr_delay_minutes) as below_buffer_count
    from layover_options
    cross join params
    left join cohort
        on
            cohort.arrival_status = 'eligible'
            and layover_options.layover_minutes - cohort.arr_delay_minutes
            < params.buffer_minutes
    group by layover_options.layover_minutes
),

final as (
    select
        below_buffer.layover_minutes,
        cohort_summary.eligible_arrivals,
        below_buffer.below_buffer_count,
        below_buffer.below_buffer_count
        / nullif(cohort_summary.eligible_arrivals, 0) as below_buffer_share,
        params.buffer_minutes,
        cohort_summary.cohort_size,
        cohort_summary.cancelled_count,
        cohort_summary.diverted_count,
        cohort_summary.missing_delay_count,
        params.start_date,
        params.end_date,
        params.arrival_window_start_hhmm,
        params.arrival_window_end_hhmm
    from below_buffer
    cross join cohort_summary
    cross join params
)

select * from final
order by layover_minutes
