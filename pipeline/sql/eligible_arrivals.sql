-- Eligible RDU -> ATL arrivals in January 2025, at any scheduled time: legs
-- that completed and have a recorded arrival delay. This is the denominator
-- layover_comparison.sql divides by, before it narrows to an arrival window.

select count(*) as eligible_arrivals
from stg_flights
where
    origin_airport = 'RDU'
    and dest_airport = 'ATL'
    and flight_date between date '2025-01-01' and date '2025-01-31'
    and not is_cancelled
    and not is_diverted
    and arr_delay_minutes is not null;
