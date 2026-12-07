-- Cancelled or diverted legs that still carry an arrival delay. BTS leaves the
-- delay empty on both, and every query relies on that: it sorts a leg into
-- cancelled or diverted before it looks at the delay. A clean source returns
-- nothing; tests/test_queries.py runs this against every source.

select
    flight_date,
    origin_airport,
    dest_airport,
    arr_delay_minutes,
    is_cancelled,
    is_diverted
from stg_flights
where
    (is_cancelled or is_diverted)
    and arr_delay_minutes is not null
