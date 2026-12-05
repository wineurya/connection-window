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

## Tests and linting

`tests/test_queries.py` checks that every source stages to the same columns and
types, and that both queries return the tables above exactly. The real-month
tests skip when the CSV isn't in `data/raw/`, which is the case in CI.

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
