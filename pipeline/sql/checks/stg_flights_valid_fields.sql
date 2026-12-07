-- Rows of stg_flights that break a basic field rule, with the rule they break.
-- A clean source returns nothing; tests/test_queries.py runs this against every
-- source.
--
-- BTS writes midnight as 2400, so a scheduled time runs from 0001 to 2400.

with

checked as (
    select
        flight_date,
        origin_airport,
        dest_airport,
        scheduled_arrival_hhmm,
        case
            when flight_date is null then 'missing flight_date'
            when origin_airport is null or dest_airport is null then 'missing airport'
            when
                not regexp_full_match(origin_airport, '[A-Z]{3}')
                or not regexp_full_match(dest_airport, '[A-Z]{3}')
                then 'airport code is not three letters'
            when scheduled_arrival_hhmm is null then 'missing scheduled arrival'
            when
                scheduled_arrival_hhmm not between 1 and 2400
                or scheduled_arrival_hhmm % 100 >= 60
                then 'scheduled arrival is not a valid hhmm'
            when is_cancelled is null or is_diverted is null then 'missing status flag'
        end as problem
    from stg_flights
)

select * from checked
where problem is not null
