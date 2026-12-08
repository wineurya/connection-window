-- The cohort both hub queries read: arrivals into the busiest airports in the
-- date range, counted by status and grouped by arrival delay. The date range,
-- airport count and buffer are set once, in int_hub_params.
--
-- Same rules as layover_comparison.sql: each arrival gets exactly one status
-- (cancelled, then diverted, then missing delay, else eligible), and only
-- eligible arrivals have a delay to compare against a layover.

create or replace view int_hub_params as
select
    date '2025-01-01' as start_date,
    date '2025-12-31' as end_date,
    25 as buffer_minutes,
    10 as airport_count;

-- One row per scheduled arrival in the date range, with its status.
create or replace view int_hub_arrivals as
select
    stg_flights.flight_date,
    stg_flights.dest_airport as airport,
    stg_flights.arr_delay_minutes,
    case
        when stg_flights.is_cancelled then 'cancelled'
        when stg_flights.is_diverted then 'diverted'
        when stg_flights.arr_delay_minutes is null then 'missing_delay'
        else 'eligible'
    end as arrival_status
from stg_flights
cross join int_hub_params
where stg_flights.flight_date between int_hub_params.start_date and int_hub_params.end_date;

-- The busiest airports by scheduled arrivals, cancelled ones included: they
-- were on the schedule. Ties go to the airport code so the order never shifts.
create or replace view int_hub_airports as
with

ranked as (
    select
        airport,
        row_number() over (order by count(*) desc, airport) as busiest_rank,
        count(*) as scheduled_arrivals,
        count(*) filter (where arrival_status = 'eligible') as eligible_arrivals,
        count(*) filter (where arrival_status = 'cancelled') as cancelled_count,
        count(*) filter (where arrival_status = 'diverted') as diverted_count,
        count(*) filter (where arrival_status = 'missing_delay') as missing_delay_count
    from int_hub_arrivals
    group by airport
)

select
    ranked.busiest_rank,
    ranked.airport,
    ranked.scheduled_arrivals,
    ranked.eligible_arrivals,
    ranked.cancelled_count,
    ranked.diverted_count,
    ranked.missing_delay_count
from ranked
cross join int_hub_params
where ranked.busiest_rank <= int_hub_params.airport_count;

-- Eligible arrivals at those airports, one row per airport and delay. Every
-- layover calculation is a sum over these few hundred rows per airport instead
-- of a pass over every flight.
create or replace view int_hub_delay_counts as
select
    int_hub_arrivals.airport,
    int_hub_arrivals.arr_delay_minutes,
    count(*) as arrival_count
from int_hub_arrivals
inner join int_hub_airports on int_hub_arrivals.airport = int_hub_airports.airport
where int_hub_arrivals.arrival_status = 'eligible'
group by int_hub_arrivals.airport, int_hub_arrivals.arr_delay_minutes;
