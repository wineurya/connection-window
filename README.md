# Connection Window

A data pipeline that measures how much time to leave between connecting flights. It runs Python, DuckDB and SQL over 7 million US flights from 2025.

[![ci](https://github.com/wineurya/connection-window/actions/workflows/ci.yml/badge.svg)](https://github.com/wineurya/connection-window/actions/workflows/ci.yml)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/dashboard-dark.png">
  <img src="docs/img/dashboard-light.png" alt="Dashboard: 7,001,619 flights; the time to leave between connecting flights runs from 1 hr 31 min at Seattle to 2 hr 21 min at Dallas/Fort Worth; a field of 56,214 faint dots, one per day and minute to spare on a 45-minute layover, shows 427,712 arrivals (18.4%) rushed.">
</picture>

## What it answers

Booking sites show a fare and a total trip time, but not how often a connection works. The cheaper ticket can have the shorter layover, and a missed connection can cost you hours. Connection Window measures that risk from real arrivals, so you can weigh it against the fare difference. A comparison page that puts the two side by side comes next.

## The data: BTS on-time flights, 2025

The project uses one public dataset, with no API key:

- **Source**: [Reporting Carrier On-Time Performance](https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ), from the U.S. Bureau of Transportation Statistics (BTS)
- **Coverage**: every domestic flight by the airlines that report to BTS, January to December 2025
- **Size**: 7,001,619 flights between 352 airports, about 350&nbsp;MB zipped
- **Fields used**: when each flight was scheduled to land, how late it landed, and whether it was cancelled or diverted
- **Provenance**: the SHA-256 hash of every file, in [`pipeline/data/SHA256SUMS`](pipeline/data/SHA256SUMS)
- **Where it lives**: not in this repo, because each month is over 200&nbsp;MB unzipped. [`fetch_bts.py`](pipeline/scripts/fetch_bts.py) downloads it from BTS into `pipeline/data/` and checks every file against those hashes. [Run it locally](#run-it-locally) has the steps.

## Tools and technologies

The pipeline runs on a laptop:

- **Language**: [Python](https://www.python.org)
- **Storage**: comma-separated values (CSV) as downloaded, [Parquet](https://parquet.apache.org) for queries
- **Transformation**: [DuckDB](https://duckdb.org) and SQL
- **Testing**: [pytest](https://pytest.org) and SQL data checks
- **Linting**: [ruff](https://docs.astral.sh/ruff/) and [sqlfluff](https://sqlfluff.com)
- **Continuous integration (CI)**: [GitHub Actions](https://github.com/features/actions)
- **Graphics**: Python and headless Chrome
- **Comparison page, next**: [React](https://react.dev) and [Vite](https://vite.dev)

## How the pipeline fits together

The pipeline runs step by step, from the BTS files to the graphics:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/architecture-dark.png">
  <img src="docs/img/architecture-light.png" alt="The pipeline, step by step: fetch_bts.py downloads and checks 12 monthly BTS ZIPs and saves them as Parquet; DuckDB reads the Parquet in memory through stg_flights, int_hub_* and three hub queries; make_chart.py draws the graphics. layover_comparison branches off stg_flights as the first check, and 32 tests and SQL data checks run on every push.">
</picture>

The bracketed steps are SQL that DuckDB runs in memory over the Parquet files. [How Connection Window works](docs/how-it-works.md) explains every layer.

## Results for the 10 busiest airports

The dashboard at the top shows the time to leave at each airport, and every day of 2025 as a field of dots.

Seattle needed 1&nbsp;hr 31&nbsp;min for 19 of 20 arrivals to land with at least 25 minutes to spare. Dallas/Fort Worth needed 2&nbsp;hr 21&nbsp;min. On a 45-minute layover, 427,712 of the 2.3 million arrivals (18.4%) left less than 25 minutes. Each dot is one day at one minute to spare, placed at how many arrivals landed with that much time. Rushed minutes are orange.

The numbers cover the arriving flight only and assume your next flight leaves on time. [How Connection Window works](docs/how-it-works.md) has the metric, the design decisions, the tests and the full table.

## Run it locally

You need:

- Python 3.11 or later
- About 4&nbsp;GB of free disk for the 2025 data
- Chrome or Edge, to redraw the graphics
- Node 20 or later, for the comparison page in `web/`

These clone the repo, install the packages, fetch the 2025 data, print the summary and run the tests:

```sh
git clone https://github.com/wineurya/connection-window.git
cd connection-window/pipeline
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
python scripts/fetch_bts.py 2025
python scripts/run_sql.py sql/hub_summary.sql --source year
python -m pytest
```

`fetch_bts.py` downloads about 350&nbsp;MB and converts it to Parquet, which took about 4 minutes on my laptop. It skips any month it already has.

To redraw the graphics, point `make_chart.py` at the Inter and Geist font files. Add the folder with Garabato for the handwritten note; without it the note falls back to a system font:

```sh
python scripts/make_chart.py --fonts path_to_font_folder --fonts path_to_garabato
```

## What I’d improve next

Five changes would make the results more useful:

- Pair each arrival with the real departure delay at the connecting airport
- Break the results down by month, time of day and airline
- Build the comparison page in `web/`, with two fares side by side and the risk of each
- Add fare lookup and a Google Flights side panel, described in [the API notes](docs/apis.md)
- Refresh the data each month as BTS publishes it

## Credits

Flight data comes from the U.S. Bureau of Transportation Statistics, which publishes it for free. The graphics use [Inter](https://rsms.me/inter/), [Geist](https://vercel.com/font) and Garabato, my handwriting, made from a font by Kimberly Geswein. All three are under the SIL Open Font License.
