-- One row per busiest arrival airport: its arrival counts and the shortest
-- layover at which no more than the target share of eligible arrivals would
-- have left less than the buffer. With a 5% target that is "out of 20 flights,
-- 19 would have let you reach your next flight without rushing", the time to
-- leave on the README chart.
--
--   below buffer = layover - arrival delay < buffer  (exactly equal is not below)
--
-- The cohort, date range and buffer come from intermediate/int_hub_arrivals.sql.
-- It looks only at the inbound flight, so it assumes the next one leaves on time.

with

params as (
    select
        int_hub_params.buffer_minutes,
        int_hub_params.start_date,
        int_hub_params.end_date,
        0.05 as max_below_buffer_share
    from int_hub_params
),

-- For each delay, how many eligible arrivals were strictly later.
later_arrivals as (
    select
        airport,
        arr_delay_minutes,
        coalesce(
            sum(arrival_count) over (
                partition by airport
                order by arr_delay_minutes desc
                rows between unbounded preceding and 1 preceding
            ),
            0
        ) as later_count
    from int_hub_delay_counts
),

-- A layover of L leaves every arrival later than L - buffer below the buffer.
-- So the shortest layover that meets the target is the buffer plus the
-- smallest delay that few enough arrivals exceed.
shortest_layover as (
    select
        later_arrivals.airport,
        min(later_arrivals.arr_delay_minutes) + params.buffer_minutes as layover_minutes
    from later_arrivals
    inner join int_hub_airports on later_arrivals.airport = int_hub_airports.airport
    cross join params
    where
        later_arrivals.later_count
        <= params.max_below_buffer_share * int_hub_airports.eligible_arrivals
    group by later_arrivals.airport, params.buffer_minutes
),

final as (
    select
        int_hub_airports.busiest_rank,
        int_hub_airports.airport,
        int_hub_airports.scheduled_arrivals,
        int_hub_airports.eligible_arrivals,
        int_hub_airports.cancelled_count,
        int_hub_airports.diverted_count,
        int_hub_airports.missing_delay_count,
        -- Null when the airport has no eligible arrivals: unavailable, not 0.
        shortest_layover.layover_minutes as shortest_layover_minutes,
        params.max_below_buffer_share,
        params.buffer_minutes,
        params.start_date,
        params.end_date
    from int_hub_airports
    left join shortest_layover on int_hub_airports.airport = shortest_layover.airport
    cross join params
)

select * from final
order by busiest_rank
