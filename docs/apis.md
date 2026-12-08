# APIs and data sources

What Connection Window uses now, and what it will need later. The pipeline
uses only the two BTS sources, and neither needs a key.

| Source | Needed for | Key? | Status |
| --- | --- | --- | --- |
| BTS On-Time Performance (PREZIP) | Arrival-delay history | No | **In use** |
| BTS field dictionary + lookup tables | Column meanings, carrier/airport codes | No | **In use** |
| OurAirports | Airport names, city, time zone hints for the UI | No | Next (comparison page) |
| SerpApi Google Flights | Automatic fare lookup | Yes | Later |
| Chrome extension APIs | Side panel beside Google Flights | No | Later |
| FlightAware AeroAPI | Data fresher than BTS; spot checks | Yes, paid | Optional |

Keys live in `.env` (copy `.env.example`). Anything with a key is called from a
server or the pipeline, never from the Vite bundle: any `VITE_`-prefixed
variable ships to every visitor.

---

## 1. BTS Reporting Carrier On-Time Performance: in use

The historical arrival data. No key, no API: monthly ZIP files of CSV.

- Starter month: [BTS January 2025 starter ZIP](https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_2025_1.zip)
- URL pattern for other months (month is not zero-padded):
  `https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_<YYYY>_<M>.zip`
- Save to `pipeline/data/raw/` (git-ignored). `scripts/fetch_bts.py` does this
  for a whole year.
- One row = one flight leg. Fields used: `FlightDate`, `Origin`, `Dest`,
  `CRSArrTime` (local `hhmm`), `ArrDelay` (signed minutes), `Cancelled`,
  `Diverted`. Useful later: `Reporting_Airline`,
  `Flight_Number_Reporting_Airline`, `OriginAirportID`, `DestAirportID`.

Notes:
- BTS publishes each month after a lag of a couple of months, so the newest
  data is never "last week". Always show the date coverage with a result.
- For multi-year work, filter on `OriginAirportID` / `DestAirportID` rather than
  the 3-letter codes, which can be reassigned over time.
- Downloads are a few hundred MB unzipped per month. DuckDB can read the CSV
  directly; convert to Parquet once you load more than a couple of months.

## 2. BTS field dictionary and lookup tables: in use

- [BTS on-time field dictionary](https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ):
  definitions for every column (check sign and null behaviour of `ArrDelay`
  here).
- Lookup tables (carrier codes → names, airport IDs → codes/names) are linked as
  downloadable CSVs from the TranStats download pages for this table and from
  the [Aviation Support Tables](https://catalog.data.gov/dataset/aviation-support-tables).
  Use them to label carriers and airports in results.

## 3. OurAirports: next, for the comparison page

Public-domain CSV of airports worldwide, refreshed nightly. Use for airport
pickers and readable names ("ATL, Hartsfield-Jackson Atlanta").

- [Open data downloads](https://ourairports.com/data/) (`airports.csv`)
- [Data dictionary](https://ourairports.com/help/data-dictionary.html)
- Join on `iata_code` = BTS `Origin`/`Dest`.

No key. Bundle a trimmed US-only subset with the web app rather than fetching
it at runtime.

## 4. SerpApi Google Flights: later, automatic fare lookup

- [SerpApi Google Flights docs](https://serpapi.com/google-flights-api)
- Key: `SERPAPI_API_KEY` in `.env`. Paid plans with a small free tier; check
  current limits on SerpApi's pricing page before relying on it.
- Must run server-side (a small API route or the Python side), because the key
  cannot be shipped in the browser. Cache responses; each search costs credits.
- Returned prices must be normalised to the same currency, passenger count and
  cabin before comparing. Keep this layer separate from the historical SQL: the
  calculation only takes a fare and a layover, wherever they came from.

## 5. Chrome extension APIs: later, side panel

Google Flights has no public API. A side panel next to it would use:

- [chrome.sidePanel](https://developer.chrome.com/docs/extensions/reference/api/sidePanel):
  host the comparison page in the side panel (design the page for ~320px
  width now).
- [chrome.storage](https://developer.chrome.com/docs/extensions/reference/api/storage):
  remember the traveler's minimum buffer and last inputs.
- [Content scripts](https://developer.chrome.com/docs/extensions/develop/concepts/content-scripts):
  only if you read itinerary details off the Google Flights page. That DOM is
  undocumented and changes without notice; treat it as fragile and review
  Google's terms before shipping it. Manual entry should always remain a
  fallback.

## 6. FlightAware AeroAPI: optional

Flight status and history fresher than BTS, useful to sanity-check a route or
fill the BTS publication lag. Paid per query with a monthly minimum on tiers
that include history; check current pricing before use.

- [AeroAPI overview and docs](https://flightaware.com/commercial/aeroapi/)
- Key: `FLIGHTAWARE_AEROAPI_KEY` in `.env`, server-side only.
- Do not mix it into the BTS cohort without labelling: different source,
  different definitions of "arrival".

## Not needed

- **Currency conversion:** both quotes must already be in the same currency, so
  there is nothing to convert. Reject mismatched inputs instead.
- **Weather / ATC delay feeds:** the metric is purely historical; adding causes
  is out of scope for now.
