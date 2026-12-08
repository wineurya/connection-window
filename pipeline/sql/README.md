# SQL

The comparison logic lives here as plain DuckDB SQL so it stays independent of
where a fare quote came from.

## Layers

| View / file | What it is |
| --- | --- |
| `raw_flights` | The BTS file(s) with their original columns, from CSV or Parquet. Created by `scripts/run_sql.py`. |
| `staging/stg_flights.sql` | One row per flight leg: the columns we use, renamed to snake_case and typed. The only place raw BTS names appear. |
| `eligible_arrivals.sql` | Eligible RDU -> ATL arrivals for the month, any time of day. |
| `layover_comparison.sql` | 45- vs 90-minute layover at a 25-minute buffer. |
| `intermediate/int_hub_arrivals.sql` | The hub cohort both hub queries read: `int_hub_params` (date range, buffer, airport count), `int_hub_arrivals` (each arrival's date and status), `int_hub_airports` (the busiest airports and their counts) and `int_hub_delay_counts` (eligible arrivals per airport and delay). |
| `hub_summary.sql` | One row per busiest airport: its counts and the shortest layover that keeps 19 of 20 arrivals at or above the buffer. |
| `hub_layover_curve.sql` | The same airports, below-buffer count and share at every layover from 30 to 180 minutes. |
| `hub_daily_delays.sql` | Eligible arrivals at the same airports, one row per day and arrival delay. The dashboard draws one dot per row. |
| `checks/*.sql` | Data checks. Each returns the rows that break one rule, so a clean source returns nothing. |

Queries read `stg_flights` or the `int_` views. `scripts/run_sql.py` builds all
of them over the real data or a synthetic fixture, so one file runs against any
source:

```powershell
python scripts\run_sql.py sql\layover_comparison.sql --source checks
python scripts\run_sql.py sql\layover_comparison.sql
```

| Source | File | Use |
| --- | --- | --- |
| `real` (default) | `data/parquet/ontime_2025_01.parquet` | BTS January 2025 (git-ignored) |
| `checks` | `fixtures/flights_checks.csv` | Synthetic boundary cases |
| `zero` | `fixtures/flights_zero_eligible.csv` | Synthetic route with no eligible arrivals |
| `year` | `data/parquet/ontime_2025_*.parquet` (must be all 12) | BTS January to December 2025 (git-ignored) |
| `hubs` | `fixtures/flights_hubs.csv` | Synthetic airports for the hub queries |
| `bad` | `fixtures/flights_bad.csv` | One row per data-check rule broken, plus one clean row |

`python scripts\fetch_bts.py 2025` downloads the months that aren't in
`data/raw/` yet and writes a Parquet copy of each to `data/parquet/`. The year
reads from Parquet: 169 MB instead of 3.2 GB of CSV, and under a second to scan.

## hub_summary.sql and hub_layover_curve.sql

Same rule and column names as the comparison, for every arrival into each
airport instead of one route and window: an arrival is below the buffer on a
layover of L minutes when `L - arrival delay < 25`. It looks only at the inbound
flight, so it assumes the next flight leaves on time. The date range, buffer and
airport count are set once, in `int_hub_params`.

- **Busiest** = most scheduled arrivals in the date range, cancelled ones
  included. Ties go to the airport code.
- **Exclusions** are counted as in the comparison: cancelled, then diverted, then
  missing delay, each arrival once. `scheduled_arrivals` is always the eligible
  count plus the three.
- **`shortest_layover_minutes`** is the shortest layover at which at most
  `max_below_buffer_share` (5%) of eligible arrivals are below the buffer;
  exactly 5% counts. It's the buffer plus the smallest delay that no more than 5%
  of arrivals exceed, so it can be longer than the 180 minutes the curve covers.
- The shortest layover and every share are null for an airport with no eligible
  arrivals: unavailable, not 0.

A test checks that the curve and the summary agree on the ranking and counts,
that the curve never rises as the layover grows, and that the shortest layover
is the first point on the curve at or under 5%. Another checks that the rows of
`hub_daily_delays.sql` add up to the summary's eligible arrivals, one row per
day and delay.

## layover_comparison.sql

One row per layover (45, 90). Columns, in order:

- `layover_minutes`, `eligible_arrivals`, `below_buffer_count`,
  `below_buffer_share` (null when there are no eligible arrivals)
- `buffer_minutes`
- `cohort_size`, `cancelled_count`, `diverted_count`, `missing_delay_count`
  (`cohort_size` is always the eligible count plus the three exclusions)
- `start_date`, `end_date`, `arrival_window_start_hhmm`,
  `arrival_window_end_hhmm`

The cohort (route, dates, arrival window, buffer) is set in the `params` CTE at
the top of the file. The window includes its start and excludes its end, so
800 to 1000 covers scheduled arrivals from 08:00 through 09:59.

## Expected results

Synthetic (`--source checks`), RDU -> ATL:

| layover_minutes | eligible_arrivals | below_buffer_count | below_buffer_share |
| ---: | ---: | ---: | ---: |
| 45 | 5 | 3 | 0.6 |
| 90 | 5 | 1 | 0.2 |

Exclusions: 1 cancelled, 1 diverted, 1 missing delay. Two other-route rows must
not be counted.

Synthetic (`--source zero`): both rows present, 0 eligible, 0 below, share null.

Real (`--source real`), RDU -> ATL, 08:00-10:00 scheduled arrival, Jan 2025:

| layover_minutes | eligible_arrivals | below_buffer_count | below_buffer_share |
| ---: | ---: | ---: | ---: |
| 45 | 74 | 10 | 0.135 |
| 90 | 74 | 4 | 0.054 |

Cohort of 77 legs: 74 eligible, 3 cancelled, 0 diverted, 0 missing delay.
`eligible_arrivals.sql` (all arrival times) returns 337.

Synthetic (`--source hubs`): KKK is the 11th busiest and left out; DDD to JJJ
tie at 2 arrivals and rank by code. Below-buffer share from
`hub_layover_curve.sql`, shortest layover from `hub_summary.sql`:

| airport | scheduled | eligible | at 45 | at 60 | at 90 | at 120 | shortest layover |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AAA | 20 | 20 | 0.25 | 0.15 | 0.05 | 0 | 90 |
| BBB | 15 | 12 | 0.167 | 0.167 | 0.167 | 0.167 | 225 |
| CCC | 3 | 0 | null | null | null | null | null |

Real (`--source year`), all of 2025, busiest first:

| airport | eligible arrivals | below buffer at 45 | at 90 | shortest layover |
| --- | ---: | ---: | ---: | ---: |
| ORD | 320,097 | 21.4% | 9.3% | 140 |
| DEN | 313,484 | 20.0% | 8.2% | 124 |
| DFW | 305,342 | 21.1% | 9.5% | 141 |
| ATL | 308,795 | 15.9% | 6.5% | 109 |
| PHX | 194,799 | 16.2% | 5.9% | 101 |
| CLT | 191,710 | 16.5% | 7.2% | 117 |
| LAX | 188,869 | 15.3% | 5.5% | 97 |
| LAS | 182,167 | 17.2% | 6.1% | 101 |
| SEA | 162,971 | 16.9% | 5.1% | 91 |
| MCO | 157,555 | 20.5% | 8.6% | 127 |

2,325,789 eligible arrivals across the ten, out of 7,001,619 flights in the year.
`hub_daily_delays.sql` splits them into 109,036 rows of day and delay.

## Data checks

Each file in `checks/` returns the rows of `stg_flights` that break one rule:

- `stg_flights_valid_fields.sql`: every field present, airport codes three
  letters, scheduled arrival a real time (BTS writes midnight as 2400).
- `stg_flights_delay_only_when_completed.sql`: no arrival delay on a cancelled
  or diverted leg. Every query relies on this when it counts exclusions first.

The tests run every check against every source and expect no rows, and run them
against `--source bad` to prove each one fires. A full-year test also pins the
row count of each month, so a missing or reissued month shows up.

## Tests and linting

`tests/test_queries.py` checks that every source stages to the same columns and
types, that the queries return the tables above exactly, and that the data
checks find nothing. The real-data tests skip when the Parquet files aren't in
`data/parquet/`, which is the case in CI.

SQL is linted with `sqlfluff` (DuckDB dialect, all lowercase; config in
`pipeline/.sqlfluff`) and Python with `ruff`. CI runs all three.

```powershell
pip install -r requirements-dev.txt
python -m pytest
ruff check .
ruff format --check .
sqlfluff lint sql
```

## Source record (real month)

- File: BTS Reporting Carrier On-Time Performance, January 2025
- ZIP: `data/raw/bts_2025_01.zip`, SHA-256
  `868387dcedaef1b8d8392e608e642219fde50d594c3cf2094aec858167629ccf`
- Extracted CSV renamed to `data/raw/ontime_2025_01.csv` (539,747 rows), with a
  Parquet copy in `data/parquet/ontime_2025_01.parquet` that the queries read

## Source record (2025)

Downloaded 2026-12-07 with `scripts/fetch_bts.py`. The SHA-256 of every ZIP is
in [`data/SHA256SUMS`](../data/SHA256SUMS); the script checks each download
against it, and `sha256sum -c ../SHA256SUMS` from `data/raw/` checks them by
hand. 7,001,619 rows across the twelve months.
