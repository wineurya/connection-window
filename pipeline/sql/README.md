# SQL

The comparison logic lives here as plain DuckDB SQL so it stays independent of
where a fare quote came from.

## Layers

| View / file | What it is |
| --- | --- |
| `raw_flights` | The CSV exactly as BTS ships it. Created by `scripts/run_sql.py`. |
| `staging/stg_flights.sql` | One row per flight leg: the columns we use, renamed to snake_case and typed. The only place raw BTS names appear. |
| `eligible_arrivals.sql` | Eligible RDU -> ATL arrivals for the month, any time of day. |
| `layover_comparison.sql` | 45- vs 90-minute layover at a 25-minute buffer. |
| `hub_summary.sql` | The 10 busiest arrival airports in 2025: tight share at 45, 60, 90 and 120 minutes, and the layover that keeps 19 of 20 arrivals at the buffer. |
| `hub_layover_curve.sql` | The same airports, tight share at every layover from 30 to 180 minutes. |

Queries read `stg_flights`. `scripts/run_sql.py` builds both views over the real
month or a synthetic fixture, so one file runs against any source:

```powershell
python scripts\run_sql.py sql\layover_comparison.sql --source checks
python scripts\run_sql.py sql\layover_comparison.sql
```

| Source | File | Use |
| --- | --- | --- |
| `real` (default) | `data/raw/ontime_2025_01.csv` | BTS January 2025 (git-ignored) |
| `checks` | `fixtures/flights_checks.csv` | Synthetic boundary cases |
| `zero` | `fixtures/flights_zero_eligible.csv` | Synthetic route with no eligible arrivals |
| `year` | `data/raw/ontime_2025_*.csv` (must be all 12) | BTS January to December 2025 (git-ignored) |
| `hubs` | `fixtures/flights_hubs.csv` | Synthetic airports for the hub queries |

`python scripts\fetch_bts.py 2025` downloads and unpacks the months that aren't
in `data/raw/` yet. A full-year query reads about 3 GB of CSV, roughly 30 seconds.

## hub_summary.sql and hub_layover_curve.sql

Same rule as the comparison, for every arrival into each airport instead of one
route and window: an arrival is tight on a layover of L minutes when
`L - arrival delay < 25`. It looks only at the inbound flight, so it assumes the
next flight leaves on time.

- **Busiest** = most scheduled arrivals in the date range, cancelled ones
  included. Ties go to the airport code.
- **Exclusions** are counted as in the comparison: cancelled, then diverted, then
  missing delay, each arrival once. `scheduled_arrivals` is always the eligible
  count plus the three.
- **`layover_for_target_minutes`** is the shortest layover where at most 5% of
  eligible arrivals are tight (exactly 5% counts). It's the buffer plus the
  smallest delay that no more than 5% of arrivals exceed, so it can be longer
  than the 180 minutes the curve covers.
- Shares and the target layover are null for an airport with no eligible arrivals.

The two files share `params` and the ranking; a test checks that the curve
matches the summary at 45, 60, 90 and 120 minutes.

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

Synthetic (`--source hubs`), `hub_summary.sql`: KKK is the 11th busiest and left
out; DDD to JJJ tie at 2 arrivals and rank by code.

| airport | scheduled | eligible | at 45 | at 60 | at 90 | at 120 | layover for 19 of 20 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| AAA | 20 | 20 | 0.25 | 0.15 | 0.05 | 0 | 90 |
| BBB | 15 | 12 | 0.167 | 0.167 | 0.167 | 0.167 | 225 |
| CCC | 3 | 0 | null | null | null | null | null |

Real (`--source year`), all of 2025, `hub_summary.sql`, busiest first:

| airport | eligible arrivals | at 45 | at 90 | layover for 19 of 20 |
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

## Tests and linting

`tests/test_queries.py` checks that every source stages to the same columns and
types, and that the queries return the tables above exactly. The real-data
tests skip when the CSVs aren't in `data/raw/`, which is the case in CI.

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
- Extracted CSV renamed to `data/raw/ontime_2025_01.csv` (539,747 rows)

## Source record (2025)

Downloaded 2026-12-07 with `scripts/fetch_bts.py`; each CSV is the one file in
its ZIP, saved as `data/raw/ontime_2025_MM.csv`. ZIP SHA-256:

| Month | SHA-256 |
| --- | --- |
| 01 | `868387dcedaef1b8d8392e608e642219fde50d594c3cf2094aec858167629ccf` |
| 02 | `12dc8dbdb3c8b3c20d4c00a8b188196ae202f781a8760871ae502a9c733d0ecd` |
| 03 | `9c80fbc2112cdbf3f0613ec2001ba019b3ad75511cd69657080736e7eda9cef4` |
| 04 | `f3718431e988e2afd53a1714dfca37f67355b6fc06b02eb506bffa39300d608c` |
| 05 | `17c3419d7169b313b2bc8ddd3fd57e1e2d4d959c35f2da17f6a5610d4bac7d63` |
| 06 | `087b75e4e059516ca1181e58955d062f341933adb2706e5b2404ed10c9ecbdc6` |
| 07 | `74309a3a734d5104b4c212390c06eb3acacff15124b9cea49ba7d69a609a0d19` |
| 08 | `405668b8a807266236a635efbc1e9364abfb756db1a5c895e45abc9c7b7684f1` |
| 09 | `adc722b1c14944451b20ddcdbeec69bbc092310ab8044f758b8f4b82fde8d017` |
| 10 | `05d14d3fd67fa3e04b97c4d6bc7386f4a6c1cda13d2506cf0e9f0a6c620ed111` |
| 11 | `6d5b68eea3ebb25f3cb2843e701a6c809b5455301b3bbd7802a20d522ed770c8` |
| 12 | `a2af96d186bc9997fef47382b8589198281c9a722286d88f30032af8ee7dcd0f` |
