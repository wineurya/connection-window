-- Eligible arrivals at the busiest airports, one row per day and arrival delay:
-- how many arrivals landed exactly that many minutes late (negative is early)
-- on that day. The dashboard draws one dot per row.
--
-- The cohort, date range and buffer come from intermediate/int_hub_arrivals.sql.

select
    int_hub_arrivals.flight_date,
    int_hub_arrivals.arr_delay_minutes,
    count(*) as arrival_count
from int_hub_arrivals
inner join int_hub_airports on int_hub_arrivals.airport = int_hub_airports.airport
where int_hub_arrivals.arrival_status = 'eligible'
group by int_hub_arrivals.flight_date, int_hub_arrivals.arr_delay_minutes
order by int_hub_arrivals.flight_date, int_hub_arrivals.arr_delay_minutes
