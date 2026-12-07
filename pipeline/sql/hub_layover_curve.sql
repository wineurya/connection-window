-- The tight share at each of the busiest arrival airports for every layover
-- from 30 to 180 minutes, one row per airport and layover. This is the curve
-- the chart draws; hub_summary.sql reads four points off the same rule.
--
--   tight = layover - arrival delay < buffer  (exactly equal is not tight)
--
-- params and the airport ranking must match hub_summary.sql. A test checks
-- that the two agree at 45, 60, 90 and 120 minutes.

with

params as (
    select
        date '2025-01-01' as start_date,
        date '2025-12-31' as end_date,
        25 as buffer_minutes,
        10 as airport_count,
        30 as shortest_layover_minutes,
        180 as longest_layover_minutes
),

arrivals as (
    select
        stg_flights.dest_airport as airport,
        stg_flights.arr_delay_minutes,
        not stg_flights.is_cancelled
        and not stg_flights.is_diverted
        and stg_flights.arr_delay_minutes is not null as is_eligible
    from stg_flights
    cross join params
    where stg_flights.flight_date between params.start_date and params.end_date
),

ranked_airports as (
    select
        airport,
        row_number() over (order by count(*) desc, airport) as busiest_rank
    from arrivals
    group by airport
),

top_airports as (
    select
        ranked_airports.airport,
        ranked_airports.busiest_rank
    from ranked_airports
    cross join params
    where ranked_airports.busiest_rank <= params.airport_count
),

-- Eligible arrivals grouped by delay, so each layover is a sum over a few
-- hundred delay values instead of every flight.
delay_counts as (
    select
        arrivals.airport,
        arrivals.arr_delay_minutes,
        count(*) as arrivals_at_delay
    from arrivals
    inner join top_airports on arrivals.airport = top_airports.airport
    where arrivals.is_eligible
    group by arrivals.airport, arrivals.arr_delay_minutes
),

eligible as (
    select
        airport,
        cast(sum(arrivals_at_delay) as bigint) as eligible_arrivals
    from delay_counts
    group by airport
),

layovers as (
    select layover.layover_minutes
    from params
    cross join
        range(
            params.shortest_layover_minutes, params.longest_layover_minutes + 1
        ) as layover (layover_minutes)
),

-- Left joins keep every airport and layover, even with nothing tight.
curve as (
    select
        top_airports.busiest_rank,
        top_airports.airport,
        layovers.layover_minutes,
        cast(coalesce(sum(delay_counts.arrivals_at_delay), 0) as bigint) as tight_count
    from top_airports
    cross join layovers
    cross join params
    left join delay_counts
        on
            top_airports.airport = delay_counts.airport
            and layovers.layover_minutes - delay_counts.arr_delay_minutes
            < params.buffer_minutes
    group by top_airports.busiest_rank, top_airports.airport, layovers.layover_minutes
),

final as (
    select
        curve.busiest_rank,
        curve.airport,
        curve.layover_minutes,
        coalesce(eligible.eligible_arrivals, 0) as eligible_arrivals,
        curve.tight_count,
        curve.tight_count / nullif(eligible.eligible_arrivals, 0) as tight_share,
        params.buffer_minutes,
        params.start_date,
        params.end_date
    from curve
    left join eligible on curve.airport = eligible.airport
    cross join params
)

select * from final
order by busiest_rank, layover_minutes
