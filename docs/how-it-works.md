# How Connection Window works

This page covers the pipeline’s layers, how the metric is defined, the design decisions, the tests and the full 2025 results. The [README](../README.md) has the summary and the setup.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="img/architecture-dark.png">
  <img src="img/architecture-light.png" alt="The pipeline, step by step: fetch_bts.py downloads and checks 12 monthly BTS ZIPs and saves them as Parquet; DuckDB reads the Parquet in memory through stg_flights, int_hub_* and three hub queries; make_chart.py draws the graphics. layover_comparison branches off stg_flights as the first check, and 32 tests and SQL data checks run on every push.">
</picture>

## Layers from raw files to results

Each layer is a set of DuckDB views over the one below it. `fetch_bts.py` keeps the CSV from each ZIP in `data/raw/` and writes the Parquet copy that the queries read. `run_sql.py` builds the views in memory over real data or a test fixture. The tests run the same SQL that produces the results.

| Layer | Model | Grain |
| --- | --- | --- |
| Raw | `raw_flights` | One row per flight, original BTS columns |
| Staging | [`stg_flights`](../pipeline/sql/staging/stg_flights.sql) | One row per flight: 7 columns, renamed and typed |
| Intermediate | [`int_hub_*`](../pipeline/sql/intermediate/int_hub_arrivals.sql) | Busiest airports, and eligible arrivals per airport and delay |
| Queries | [`sql/*.sql`](../pipeline/sql) | One row per airport, per airport and layover, per day and delay, or per layover |
| Checks | [`sql/checks/*.sql`](../pipeline/sql/checks) | Rows that break a rule; none when the data is clean |

The [SQL reference](../pipeline/sql/README.md) documents every column, fixture and expected result.

## How the metric is defined

Every number comes from one rule: an arrival is below the buffer when it leaves less than 25 minutes to make the next flight.

| Term | Definition |
| --- | --- |
| Minutes to spare | `scheduled layover - ArrDelay`. The delay is signed, so an early arrival adds time. |
| Below the buffer | Minutes to spare `< 25`. Exactly 25 isn’t below. The graphics call this “rushed”. |
| Status | Checked in order: cancelled, diverted, missing delay, else eligible. Shares use eligible arrivals only; the queries count and report the other three. |
| Time to leave | The 95th percentile of arrival delay plus the 25-minute buffer: the shortest layover at which at most 5% of eligible arrivals fall below the buffer. The SQL calls it `shortest_layover_minutes`. |
| Busiest | Most scheduled arrivals in 2025, cancellations included. Ties go to the airport code. |

An airport with no eligible arrivals gets null, never 0%.

## Design decisions and trade-offs

Five decisions shaped the pipeline:

- **DuckDB and Parquet instead of a cluster**: A year of flights is 7 million rows. As zstd Parquet it takes 169&nbsp;MB and scans in 0.6 seconds on a laptop, and each hub query runs in about 3 seconds. Spark or a cloud warehouse would add setup without changing the answer.
- **Group before joining**: The intermediate layer collapses each airport’s arrivals to one row per distinct delay, 670 to 1,356 rows instead of up to 320,097. The 151-point layover curve for 10 airports is then a small join.
- **One set of SQL for tests and results**: Every query reads views that `run_sql.py` can build over a fixture, so a test runs the same file that produced the graphics.
- **No orchestrator**: The input is a finished year of monthly files. `fetch_bts.py` skips finished steps and checks every hash, which covers what a scheduler would add here.
- **Pinned results**: Snapshot tests fix each month’s row count and the headline numbers, so a reissued BTS file or a logic change fails a test instead of changing a chart unnoticed.

## How the results are tested

Thirty-two pytest tests guard the results, including the SQL data checks:

- **Fixture tests**: 20 tests use small files with hand-checked answers and run in CI on every push and pull request.
- **Real-data tests**: 12 tests run against the 2025 files on a laptop and skip in CI, where the data isn’t fetched.
- **Edge cases**: each has its own fixture row, including a layover that leaves exactly 25 minutes, each exclusion type, a tie in the airport ranking, an airport with only cancelled flights, and an 11th airport that must be left out.
- **Data checks**: `sql/checks/` returns any row with a missing field, an airport code that isn’t three letters, an impossible time, or a delay on a cancelled or diverted flight. The checks run against every source and against `fixtures/flights_bad.csv`, which proves each one fires.
- **Linting**: ruff, ruff format and sqlfluff run in CI with the tests and the web build.

## Results for 2025

The 10 busiest airports needed between 1&nbsp;hr 31&nbsp;min and 2&nbsp;hr 21&nbsp;min for 19 of 20 arrivals to leave at least 25 minutes.

### The 10 busiest airports

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="img/layover-by-airport-dark.png">
  <img src="img/layover-by-airport-light.png" alt="Bar chart: how much time to leave between flights when changing planes at the 10 busiest US airports in 2025, from 1 hr 31 min at Seattle to 2 hr 21 min at Dallas/Fort Worth.">
</picture>

The table comes from [`hub_summary.sql`](../pipeline/sql/hub_summary.sql) and [`hub_layover_curve.sql`](../pipeline/sql/hub_layover_curve.sql), longest time to leave first:

| Airport | Eligible arrivals | Rushed on a 45-min layover | Time to leave |
| --- | ---: | ---: | ---: |
| Dallas/Fort Worth (DFW) | 305,342 | 21.1% | 2 hr 21 min |
| Chicago O’Hare (ORD) | 320,097 | 21.4% | 2 hr 20 min |
| Orlando (MCO) | 157,555 | 20.5% | 2 hr 7 min |
| Denver (DEN) | 313,484 | 20.0% | 2 hr 4 min |
| Charlotte (CLT) | 191,710 | 16.5% | 1 hr 57 min |
| Atlanta (ATL) | 308,795 | 15.9% | 1 hr 49 min |
| Phoenix (PHX) | 194,799 | 16.2% | 1 hr 41 min |
| Las Vegas (LAS) | 182,167 | 17.2% | 1 hr 41 min |
| Los Angeles (LAX) | 188,869 | 15.3% | 1 hr 37 min |
| Seattle (SEA) | 162,971 | 16.9% | 1 hr 31 min |

The queries count cancelled and diverted flights separately, so the table leaves them out.

### First check: RDU to ATL mornings, January 2025

The first milestone was one route, small enough to verify by hand. [`layover_comparison.sql`](../pipeline/sql/layover_comparison.sql) compares a 45-minute and a 90-minute layover. It covers flights from Raleigh-Durham (RDU) scheduled to land in Atlanta (ATL) between 8 and 10 AM:

| Layover | Eligible arrivals | Below the buffer | Share |
| ---: | ---: | ---: | ---: |
| 45 min | 74 | 10 | 13.5% |
| 90 min | 74 | 4 | 5.4% |

Three cancelled flights are left out. At 74 flights, this checks the pipeline; it isn’t a finding.

## What the numbers don’t cover

The results describe 2025, with four limits:

- They look at the arriving flight only and assume your next flight leaves on time. A late departure gives some of that time back, so the numbers lean cautious.
- They don’t model gate distance, terminal changes or airline minimum connection times.
- A cancelled arrival is a different problem from a rushed connection, so the queries count cancellations separately.
- They cover 2025 and the airlines that report to BTS. They describe what happened, not what will.

## Where everything lives

The repo splits into the pipeline, the docs and the comparison page:

```text
connection-window/
├── .github/workflows/ci.yml   lint, test and build on every push
├── docs/
│   ├── how-it-works.md        this page
│   ├── apis.md                data sources and APIs, and when each needs a key
│   └── img/                   the README graphics, light and dark
├── pipeline/
│   ├── data/
│   │   ├── SHA256SUMS         hash of every BTS file the results come from
│   │   ├── raw/               BTS ZIPs and CSVs (git-ignored)
│   │   ├── parquet/           Parquet copies the queries read (git-ignored)
│   │   └── db/                local DuckDB files (git-ignored)
│   ├── fixtures/              small CSVs with hand-checked answers
│   ├── scripts/
│   │   ├── fetch_bts.py       download, verify and convert BTS months
│   │   ├── run_sql.py         run any SQL file against real data or a fixture
│   │   ├── make_chart.py      draw the README graphics
│   │   ├── marker.js          the hand-drawn marker, from my portfolio
│   │   ├── marks.js           ring, swipe and pen note on the graphics
│   │   └── check_duckdb.py    DuckDB smoke check
│   ├── sql/
│   │   ├── staging/           stg_flights
│   │   ├── intermediate/      int_hub_* views
│   │   ├── checks/            data checks
│   │   ├── hub_summary.sql
│   │   ├── hub_layover_curve.sql
│   │   ├── hub_daily_delays.sql
│   │   ├── layover_comparison.sql
│   │   ├── eligible_arrivals.sql
│   │   └── README.md          columns, fixtures and expected results
│   ├── tests/test_queries.py
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── requirements-dev.txt
└── web/                       React, TypeScript and Vite comparison page
```
