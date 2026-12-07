-- For the busiest arrival airports, how often an inbound flight's arrival delay
-- would have left less than the buffer on a given layover, and how long a
-- layover would have had to be for all but a target share of arrivals to keep
-- the buffer.
--
--   remaining minutes = layover - arrival delay
--   tight             = remaining minutes < buffer  (exactly equal is not tight)
--
-- Same rule as layover_comparison.sql, applied to every arrival into each
-- airport instead of one route and window. It only looks at the inbound
-- flight: it assumes the next flight leaves on time.

with

params as (
    select
        date '2025-01-01' as start_date,
        date '2025-12-31' as end_date,
        25 as buffer_minutes,
        10 as airport_count,
        -- "19 of 20 arrivals keep the buffer"
        0.05 as target_tight_share
),

-- Each arrival gets exactly one status, cancelled and diverted first so they
-- stay out of missing_delay (they have no delay either).
arrivals as (
    select
        stg_flights.dest_airport as airport,
        stg_flights.arr_delay_minutes,
        case
            when stg_flights.is_cancelled then 'cancelled'
            when stg_flights.is_diverted then 'diverted'
            when stg_flights.arr_delay_minutes is null then 'missing_delay'
            else 'eligible'
        end as arrival_status
    from stg_flights
    cross join params
    where stg_flights.flight_date between params.start_date and params.end_date
),

-- Busiest by scheduled arrivals, cancelled ones included: they were on the
-- schedule. Ties go to the airport code so the order never shifts.
ranked_airports as (
    select
        airport,
        count(*) as scheduled_arrivals,
        row_number() over (order by count(*) desc, airport) as busiest_rank
    from arrivals
    group by airport
),

top_airports as (
    select
        ranked_airports.airport,
        ranked_airports.scheduled_arrivals,
        ranked_airports.busiest_rank
    from ranked_airports
    cross join params
    where ranked_airports.busiest_rank <= params.airport_count
),

counts as (
    select
        arrivals.airport,
        count(*) filter (where arrivals.arrival_status = 'eligible') as eligible_arrivals,
        count(*) filter (where arrivals.arrival_status = 'cancelled') as cancelled_count,
        count(*) filter (where arrivals.arrival_status = 'diverted') as diverted_count,
        count(*) filter (
            where arrivals.arrival_status = 'missing_delay'
        ) as missing_delay_count,
        count(*) filter (
            where
            arrivals.arrival_status = 'eligible'
            and 45 - arrivals.arr_delay_minutes < params.buffer_minutes
        ) as tight_at_45,
        count(*) filter (
            where
            arrivals.arrival_status = 'eligible'
            and 60 - arrivals.arr_delay_minutes < params.buffer_minutes
        ) as tight_at_60,
        count(*) filter (
            where
            arrivals.arrival_status = 'eligible'
            and 90 - arrivals.arr_delay_minutes < params.buffer_minutes
        ) as tight_at_90,
        count(*) filter (
            where
            arrivals.arrival_status = 'eligible'
            and 120 - arrivals.arr_delay_minutes < params.buffer_minutes
        ) as tight_at_120
    from arrivals
    inner join top_airports on arrivals.airport = top_airports.airport
    cross join params
    group by arrivals.airport
),

-- One row per airport and distinct delay, with how many eligible arrivals were
-- strictly later than that delay.
delay_tail as (
    select
        airport,
        arr_delay_minutes,
        coalesce(
            sum(count(*)) over (
                partition by airport
                order by arr_delay_minutes desc
                rows between unbounded preceding and 1 preceding
            ),
            0
        ) as later_arrivals
    from arrivals
    where
        arrival_status = 'eligible'
        and airport in (select top_airports.airport from top_airports)
    group by airport, arr_delay_minutes
),

-- The shortest layover that keeps the tight share at or under the target.
-- A layover of L is tight for every arrival later than L - buffer, so the
-- answer is buffer + the smallest delay that few enough arrivals exceed.
layover_for_target as (
    select
        delay_tail.airport,
        min(delay_tail.arr_delay_minutes) + params.buffer_minutes as layover_minutes
    from delay_tail
    inner join counts on delay_tail.airport = counts.airport
    cross join params
    where delay_tail.later_arrivals <= params.target_tight_share * counts.eligible_arrivals
    group by delay_tail.airport, params.buffer_minutes
),

final as (
    select
        top_airports.busiest_rank,
        top_airports.airport,
        top_airports.scheduled_arrivals,
        counts.eligible_arrivals,
        counts.cancelled_count,
        counts.diverted_count,
        counts.missing_delay_count,
        counts.tight_at_45 / nullif(counts.eligible_arrivals, 0) as tight_share_at_45,
        counts.tight_at_60 / nullif(counts.eligible_arrivals, 0) as tight_share_at_60,
        counts.tight_at_90 / nullif(counts.eligible_arrivals, 0) as tight_share_at_90,
        counts.tight_at_120 / nullif(counts.eligible_arrivals, 0) as tight_share_at_120,
        layover_for_target.layover_minutes as layover_for_target_minutes,
        params.target_tight_share,
        params.buffer_minutes,
        params.start_date,
        params.end_date
    from top_airports
    inner join counts on top_airports.airport = counts.airport
    left join layover_for_target on top_airports.airport = layover_for_target.airport
    cross join params
)

select * from final
order by busiest_rank
