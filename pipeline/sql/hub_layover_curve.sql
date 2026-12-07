-- For each busiest arrival airport and every layover from 30 to 180 minutes,
-- how many eligible arrivals would have left less than the buffer. Same columns
-- as layover_comparison.sql, one row per airport and layover.
--
--   below buffer = layover - arrival delay < buffer  (exactly equal is not below)
--
-- The cohort, date range and buffer come from intermediate/int_hub_arrivals.sql.

with

params as (
    select
        int_hub_params.buffer_minutes,
        int_hub_params.start_date,
        int_hub_params.end_date,
        30 as shortest_layover_minutes,
        180 as longest_layover_minutes
    from int_hub_params
),

layovers as (
    select layover.layover_minutes
    from params
    cross join
        range(
            params.shortest_layover_minutes, params.longest_layover_minutes + 1
        ) as layover (layover_minutes)
),

-- Left join so every airport and layover gets a row, even with nothing below.
below_buffer as (
    select
        int_hub_airports.airport,
        layovers.layover_minutes,
        cast(coalesce(sum(int_hub_delay_counts.arrival_count), 0) as bigint)
            as below_buffer_count
    from int_hub_airports
    cross join layovers
    cross join params
    left join int_hub_delay_counts
        on
            int_hub_airports.airport = int_hub_delay_counts.airport
            and layovers.layover_minutes - int_hub_delay_counts.arr_delay_minutes
            < params.buffer_minutes
    group by int_hub_airports.airport, layovers.layover_minutes
),

final as (
    select
        int_hub_airports.busiest_rank,
        int_hub_airports.airport,
        below_buffer.layover_minutes,
        int_hub_airports.eligible_arrivals,
        below_buffer.below_buffer_count,
        -- Null when the airport has no eligible arrivals: unavailable, not 0%.
        below_buffer.below_buffer_count
        / nullif(int_hub_airports.eligible_arrivals, 0) as below_buffer_share,
        params.buffer_minutes,
        params.start_date,
        params.end_date
    from below_buffer
    inner join int_hub_airports on below_buffer.airport = int_hub_airports.airport
    cross join params
)

select * from final
order by busiest_rank, layover_minutes
