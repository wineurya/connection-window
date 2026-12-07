# Connection Window

[![ci](https://github.com/wineurya/connection-window/actions/workflows/ci.yml/badge.svg)](https://github.com/wineurya/connection-window/actions/workflows/ci.yml)

A price-first flight comparison tool. A traveler has two itineraries that share
the same inbound flight into **ATL**. One fare is cheaper and may leave less
connection time. Connection Window pairs the **fare difference** with how often
comparable historical arrivals would have left **less than the traveler's own
minimum buffer** before the next scheduled departure.

The planned first surface is a shareable standalone comparison page that also
works at Chrome side-panel width. Travelers enter two quoted itinerary totals
(same currency, same passenger count, same cabin) and each option's scheduled
layover length, then set their minimum buffer.

Arrival history comes from public BTS Reporting Carrier On-Time Performance
data. Automatic fare lookup (SerpApi) and a Google Flights Chrome side panel are
possible later integrations; the historical calculation does not depend on
where a quote came from.

## Where it stands

The data pipeline and the first comparison are done. The comparison page is
next; `web/` is a placeholder for now.

- **Data:** 539,747 BTS on-time records for January 2025 (public, no key
  needed), read through a typed `stg_flights` staging view in DuckDB.
- **First result:** for RDU -> ATL morning arrivals, 13.5% (10 of 74) would
  have left under 25 minutes on a 45-minute layover, vs 5.4% (4 of 74) on a
  90-minute one. Details under [First milestone](#first-milestone).
- **Tests:** 9 pytest checks. 6 run on small synthetic files with hand-checked
  answers (exact thresholds, and an empty cohort reported as unavailable, not
  0%). 3 pin the real month and skip when the BTS file isn't downloaded, as in
  CI.
- **CI:** GitHub Actions runs ruff, sqlfluff, the tests and the web build on
  every push to `main` and every pull request.

## Layout

| Path | What it is |
| --- | --- |
| `web/` | React + TypeScript + Vite. A placeholder page for now; the comparison runs in the pipeline. |
| `pipeline/` | Python + DuckDB. Loading BTS data and the SQL that drives the comparison. |
| `pipeline/sql/` | Comparison SQL. Queries read the `stg_flights` staging view. |
| `pipeline/scripts/run_sql.py` | Runs a SQL file against the real month or a fixture. |
| `pipeline/scripts/check_duckdb.py` | `SELECT 1` smoke check. |
| `pipeline/fixtures/` | Tiny synthetic CSVs with hand-checked answers. |
| `pipeline/tests/` | pytest checks for the staging view and queries. |
| `pipeline/data/raw/` | Put downloaded BTS ZIP/CSV files here. Git-ignored. |
| `pipeline/data/db/` | Local `.duckdb` files. Git-ignored. |
| `docs/apis.md` | Data sources and APIs, keys, and when each is needed. |

## Setup and run

Requires Node 20+ and Python 3.11+. Commands are run from the repo root unless
noted.

### Web

```sh
cd web
npm install
npm run dev      # http://localhost:5173
npm run build    # type-check + production build to web/dist
```

These are the same in Windows PowerShell.

### Pipeline (DuckDB)

macOS / Linux:

```sh
cd pipeline
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/check_duckdb.py
```

Windows PowerShell:

```powershell
cd pipeline
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts\check_duckdb.py
```

If PowerShell blocks `Activate.ps1`, skip activation and call the venv's Python
directly: `.\.venv\Scripts\python.exe scripts\check_duckdb.py`.

Expected output: `DuckDB <version> OK: SELECT 1 -> 1`.

Dependencies are declared in `pipeline/pyproject.toml`, mirrored in
`pipeline/requirements.txt`.

## Data

Download a BTS monthly ZIP and place it in `pipeline/data/raw/` (unzipped CSV
next to it is fine). Raw files and `.duckdb` databases are git-ignored.

- Starter month: [BTS January 2025 starter ZIP](https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_2025_1.zip)
- Field definitions: [BTS on-time field dictionary](https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ)

Fields the comparison relies on: `FlightDate`, `Origin`, `Dest`, `CRSArrTime`
(scheduled arrival, local time, `hhmm`), `ArrDelay` (signed minutes; negative =
early), `Cancelled`, `Diverted`. Confirm names against the dictionary and the
CSV header when you load your month.

DuckDB can query the CSV directly, e.g.
`SELECT * FROM read_csv_auto('data/raw/<file>.csv') LIMIT 5;`

## The metric

**One source row = one flight leg.**

### Cohort

For a comparison, both options share one cohort of historical inbound flights:

- same inbound **origin** airport,
- destination **ATL**,
- scheduled local arrival time (`CRSArrTime`) inside a stated **window**
  (e.g. 14:00–15:00),
- over a stated **date range** (e.g. 2025-01-01 to 2025-01-31).

The date range and time window are always reported with the result. Because
both options take the same inbound flight, they use the **same cohort and the
same denominator**; only the layover length differs.

### Calculation

```
remaining_minutes = scheduled_layover_minutes - arrival_delay_minutes
below_buffer      = remaining_minutes < minimum_buffer_minutes
```

- `arrival_delay_minutes` is signed `ArrDelay`, so early gate arrivals add time.
- A flight counts as below buffer only when strictly less than the buffer;
  exactly equal is not below.
- Example: a 25-minute delay leaves 20 minutes on a 45-minute layover and 65
  minutes on a 90-minute layover. With a 25-minute buffer, it counts as below
  buffer for the 45-minute option only.

### Denominator and exclusions

- **Eligible** = completed arrivals with a valid (non-null) `ArrDelay`.
- **Excluded and counted separately**, in this order so each row is counted
  once: cancelled (`Cancelled = 1`), diverted (`Diverted = 1`), then missing
  `ArrDelay` among the rest.
- `cohort rows = eligible + cancelled + diverted + missing delay`.
- An empty eligible set produces an **unavailable** result, not 0%.

### Output (per option)

- traveler-provided fare and scheduled layover,
- below-buffer count,
- eligible sample count,
- below-buffer share (`below / eligible`),
- date coverage (range and time window), plus exclusion counts.

The trade-off is explained as the **fare difference** alongside the **change in
below-buffer share**, e.g. "Option A saves $84; in Jan 2025, 18 of 212
comparable arrivals (8.5%) would have left under 25 minutes, vs 2 of 212 (0.9%)
for Option B."

The result describes historical time remaining before the next scheduled
departure. It is not a prediction and not a misconnect probability: it ignores
gate distance, minimum connection times, and whether the outbound also left
late.

## First milestone

Done: `pipeline/sql/layover_comparison.sql` compares a **45-minute** and a
**90-minute** layover with a **25-minute** buffer for RDU -> ATL arrivals
scheduled 08:00-10:00 in January 2025.

| Layover | Eligible | Below buffer | Share |
| ---: | ---: | ---: | ---: |
| 45 min | 74 | 10 | 13.5% |
| 90 min | 74 | 4 | 5.4% |

In words: in Jan 2025, 10 of 74 comparable morning RDU arrivals (13.5%) would
have left under 25 minutes on a 45-minute layover, vs 4 of 74 (5.4%) on a
90-minute one. 3 cancelled flights were excluded.

Run it, and the tests, from `pipeline/`:

```powershell
python scripts\run_sql.py sql\layover_comparison.sql
python -m pytest
```

See [pipeline/sql/README.md](pipeline/sql/README.md) for the staging layer, the
fixture cases, linting, and the exact source file the numbers come from.

## APIs and keys

See [docs/apis.md](docs/apis.md) for every data source and API the product is
likely to need, which ones need keys, and when. Only BTS data is needed for the
first milestone, and it needs no key. For later keys, copy `.env.example` to
`.env` (git-ignored):

```powershell
Copy-Item .env.example .env
```

## Later integrations (not started)

- [SerpApi Google Flights docs](https://serpapi.com/google-flights-api) for automatic fare lookup.
- [Chrome side-panel docs](https://developer.chrome.com/docs/extensions/reference/api/sidePanel) for showing the comparison beside Google Flights.

Any API keys go in an untracked `.env`; never commit them.
