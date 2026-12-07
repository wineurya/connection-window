# Connection Window

[![ci](https://github.com/wineurya/connection-window/actions/workflows/ci.yml/badge.svg)](https://github.com/wineurya/connection-window/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab)
![DuckDB](https://img.shields.io/badge/DuckDB-SQL-fff000)

A Python, DuckDB and SQL pipeline over every US domestic flight in 2025 that
answers one question: when you change planes, how much time should you leave
between flights?

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/layover-by-airport-dark.png">
  <img src="docs/img/layover-by-airport-light.png" alt="Bar chart: how much time to leave between flights when changing planes at the 10 busiest US airports in 2025, from 1 hr 31 min at Seattle to 2 hr 21 min at Dallas/Fort Worth.">
</picture>

## Motivation

Booking sites show a fare and a total trip time, but not how often a connection
actually works. The cheaper itinerary often has the shorter layover, and a
missed connection can cost hours. Connection Window puts a number on that risk
from real arrival history, so a traveler can weigh it against the fare
difference. The pipeline and the analysis are done; the comparison page in
`web/` is next.

## Key findings

- **The time to leave depends on the airport.** For 19 of 20 flights to land
  with at least 25 minutes to spare, a layover needed 1 hr 31 min at Seattle and
  2 hr 21 min at Dallas/Fort Worth.
- **A 45-minute layover left you rushing on 15 to 21% of arrivals** at the 10
  busiest airports.
- **Busy doesn't mean slow.** Atlanta, the 4th busiest, needed less time than
  Chicago, Denver or Dallas/Fort Worth. Orlando, the 10th busiest, needed the
  3rd longest.

Full table under [Results](#results).

## Dataset

[BTS Reporting Carrier On-Time Performance](https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ),
January to December 2025: one row per US domestic flight by the airlines that
report to the Bureau of Transportation Statistics. Public, no key needed.

| | |
| --- | --- |
| Flights | 7,001,619 across 352 airports |
| Files | 12 monthly ZIPs, about 350 MB (3.2 GB of CSV, 169 MB as Parquet) |
| Fields used | `FlightDate`, `Origin`, `Dest`, `CRSArrTime`, `ArrDelay`, `Cancelled`, `Diverted` |
| Provenance | SHA-256 of every file in [`pipeline/data/SHA256SUMS`](pipeline/data/SHA256SUMS) |

## Tools and technologies

- **Python 3.12** for ingestion, the query runner and the chart
- **DuckDB** and **SQL** for every transformation, over **Parquet**
- **pytest** for data and query tests, **ruff** and **sqlfluff** for linting
- **GitHub Actions** for CI on every push and pull request
- **React, TypeScript and Vite** for the comparison page (in progress)

## Architecture

```mermaid
flowchart LR
    bts["BTS on-time ZIPs<br/>12 months, 2025"] -->|"fetch_bts.py<br/>SHA-256 check"| parquet["Parquet<br/>data/parquet"]
    parquet --> stg["stg_flights<br/>staging"]
    stg --> hubs["int_hub_*<br/>intermediate"]
    stg --> cmp["layover_comparison.sql"]
    stg -.-> checks["checks/*.sql<br/>data checks"]
    hubs --> summary["hub_summary.sql"]
    hubs --> curve["hub_layover_curve.sql"]
    summary --> chart["make_chart.py<br/>docs/img"]
    curve --> chart
```

`fetch_bts.py` keeps the CSV from each ZIP in `data/raw/` and queries read the
Parquet copy. `scripts/run_sql.py` builds every view in memory over any source,
real data or a test fixture, so the same SQL file runs unchanged against both.

| Layer | Where | Grain |
| --- | --- | --- |
| Raw | `raw_flights`, over CSV or Parquet | One row per flight leg, original BTS columns |
| Staging | [`sql/staging/stg_flights.sql`](pipeline/sql/staging/stg_flights.sql) | One row per flight leg: 7 columns, renamed and typed |
| Intermediate | [`sql/intermediate/int_hub_arrivals.sql`](pipeline/sql/intermediate/int_hub_arrivals.sql) | The hub cohort: busiest airports and eligible arrivals per airport and delay |
| Queries | [`sql/*.sql`](pipeline/sql) | Per airport (summary), per airport and layover (curve), per layover (comparison) |
| Checks | [`sql/checks/*.sql`](pipeline/sql/checks) | Rows that break a rule; empty when the data is clean |

## Metric definitions

- **Minutes to spare** = scheduled layover minus arrival delay. The delay is
  signed, so an early arrival adds time.
- **Below the buffer** (shown as "rushed") = under 25 minutes to spare. Exactly
  25 is not below.
- **Each arrival gets one status**, checked in this order: cancelled, diverted,
  missing delay, else eligible. Shares use eligible arrivals only; the other
  three are counted and reported, never dropped silently.
- **Shortest layover** = the shortest layover at which at most 5% of eligible
  arrivals were below the buffer: out of 20 flights, 19 would have let you reach
  your next flight without rushing.
- **No eligible arrivals** gives an unavailable (null) result, never 0%.

Every column, fixture case and expected result is in
[`pipeline/sql/README.md`](pipeline/sql/README.md).

## Data quality and testing

- **30 pytest tests.** 19 run in CI on small fixtures with hand-checked answers;
  11 run on the real data and pin its results, and skip when it isn't fetched.
- **Edge cases are tested exactly:** a layover that leaves exactly 25 minutes,
  each exclusion type, ties in the airport ranking, an airport with only
  cancelled flights, and an 11th airport that must be left out.
- **Data checks** in `sql/checks/` look for missing fields, airport codes that
  aren't three letters, impossible times, and a delay on a cancelled or diverted
  leg. They run against every source, and against a file of bad rows to prove
  each one fires.
- **Snapshots** pin each 2025 month's row count and the headline results, so a
  reissued file shows up as a failing test.
- **CI** runs ruff, ruff format, sqlfluff, pytest and the web build on every
  push to `main` and every pull request.

## Results

### The 10 busiest airports, 2025

From [`hub_summary.sql`](pipeline/sql/hub_summary.sql) and
[`hub_layover_curve.sql`](pipeline/sql/hub_layover_curve.sql):

| Changing planes at | Flights landed | Rushed on a 45-min layover | Time to leave |
| --- | ---: | ---: | ---: |
| Dallas/Fort Worth (DFW) | 305,342 | 21.1% | 2 hr 21 min |
| Chicago O'Hare (ORD) | 320,097 | 21.4% | 2 hr 20 min |
| Orlando (MCO) | 157,555 | 20.5% | 2 hr 7 min |
| Denver (DEN) | 313,484 | 20.0% | 2 hr 4 min |
| Charlotte (CLT) | 191,710 | 16.5% | 1 hr 57 min |
| Atlanta (ATL) | 308,795 | 15.9% | 1 hr 49 min |
| Phoenix (PHX) | 194,799 | 16.2% | 1 hr 41 min |
| Las Vegas (LAS) | 182,167 | 17.2% | 1 hr 41 min |
| Los Angeles (LAX) | 188,869 | 15.3% | 1 hr 37 min |
| Seattle (SEA) | 162,971 | 16.9% | 1 hr 31 min |

"Flights landed" counts eligible arrivals; cancelled and diverted flights are
reported separately.

### First check: RDU to ATL mornings, January 2025

The first milestone was one route, small enough to verify by hand:
[`layover_comparison.sql`](pipeline/sql/layover_comparison.sql) compares a 45-
and a 90-minute layover for flights from Raleigh-Durham scheduled to land in
Atlanta between 8 and 10 AM.

| Layover | Eligible | Below the buffer | Share |
| ---: | ---: | ---: | ---: |
| 45 min | 74 | 10 | 13.5% |
| 90 min | 74 | 4 | 5.4% |

Three cancelled flights were left out. With 74 flights this is a check of the
pipeline, not a finding; the full year above is the result.

## Getting started

**Prerequisites:** Python 3.11+ and about 4 GB of free disk for the 2025 data.
Chrome or Edge only to redraw the chart; Node 20+ only for `web/`.

```sh
cd pipeline
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

python scripts/fetch_bts.py 2025       # download, verify and convert all 12 months
python scripts/run_sql.py sql/hub_summary.sql --source year
python -m pytest
```

Other useful commands, from `pipeline/`:

```sh
python scripts/run_sql.py sql/hub_summary.sql --source hubs   # any query, against a fixture
python scripts/make_chart.py --fonts <folder with Inter and Geist .woff2 files>
ruff check . && ruff format --check . && sqlfluff lint sql
```

The comparison page (placeholder for now):

```sh
cd web
npm install
npm run dev                            # http://localhost:5173
```

## Project structure

```
connection-window/
├── .github/workflows/ci.yml   lint, test and build on every push and pull request
├── docs/
│   ├── apis.md                data sources and APIs, and when each needs a key
│   └── img/                   the chart at the top of this README
├── pipeline/
│   ├── data/
│   │   ├── SHA256SUMS         hash of every BTS file the results come from
│   │   ├── raw/               BTS ZIPs and CSVs (git-ignored)
│   │   ├── parquet/           typed Parquet copies (git-ignored)
│   │   └── db/                local DuckDB files (git-ignored)
│   ├── fixtures/              small CSVs with hand-checked answers
│   ├── scripts/
│   │   ├── fetch_bts.py       download, verify and convert BTS months
│   │   ├── run_sql.py         run any SQL file against real data or a fixture
│   │   ├── make_chart.py      draw the README chart
│   │   └── check_duckdb.py    DuckDB smoke check
│   ├── sql/
│   │   ├── staging/           stg_flights
│   │   ├── intermediate/      int_hub_* views
│   │   ├── checks/            data checks
│   │   ├── hub_summary.sql
│   │   ├── hub_layover_curve.sql
│   │   ├── layover_comparison.sql
│   │   ├── eligible_arrivals.sql
│   │   └── README.md          columns, fixtures and expected results
│   └── tests/
│       └── test_queries.py
└── web/                       React + TypeScript + Vite comparison page
```

## Limitations

- **Inbound flights only.** It assumes the next flight left on time; a late
  departure gives some of the time back, so the results lean cautious.
- **No airport layout.** Gate distance, terminal changes and airline minimum
  connection times aren't modeled.
- **Cancellations are a different problem.** A cancelled inbound is counted
  separately, not as a rushed connection.
- **One year, reporting airlines only.** It's a record of 2025, not a
  prediction.

## Roadmap

- Pair each arrival with real departure delays at the connecting airport
- Break results down by month, time of day and airline
- Build the comparison page in `web/`: two quoted fares side by side, each with
  its historical risk
- Automatic fare lookup and a Google Flights side panel; keys go in `.env`
  (copy `.env.example`, never committed), see [`docs/apis.md`](docs/apis.md)
