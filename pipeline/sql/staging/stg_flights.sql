-- One row per flight leg from the BTS on-time file, trimmed to the columns the
-- comparison needs, renamed to snake_case and typed. This is the only place
-- the raw PascalCase BTS names appear.
--
-- arr_delay_minutes is signed (early arrivals are negative) and is null on
-- every cancelled or diverted leg. scheduled_arrival_hhmm is local time as an
-- integer, e.g. 905 for 09:05.

create or replace view stg_flights as
select
    FlightDate as flight_date,
    Origin as origin_airport,
    Dest as dest_airport,
    cast(CRSArrTime as integer) as scheduled_arrival_hhmm,
    cast(ArrDelay as integer) as arr_delay_minutes,
    Cancelled = 1 as is_cancelled,
    Diverted = 1 as is_diverted
from raw_flights;
