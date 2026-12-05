"""Run a SQL file against the real BTS month or a synthetic fixture.

Each connection gets two views:
    raw_flights   the CSV as BTS ships it
    stg_flights   sql/staging/stg_flights.sql on top of raw_flights

Queries read stg_flights, so the same file runs unchanged against any source.

Usage (from pipeline/):
    python scripts/run_sql.py sql/layover_comparison.sql                  # real Jan 2025 month
    python scripts/run_sql.py sql/layover_comparison.sql --source checks  # boundary-case fixture
    python scripts/run_sql.py sql/layover_comparison.sql --source zero    # empty-cohort fixture
    python scripts/run_sql.py --sql "describe stg_flights"                # one-off query
"""

import argparse
import sys
from pathlib import Path

import duckdb

PIPELINE = Path(__file__).resolve().parent.parent
STAGING_SQL = PIPELINE / "sql" / "staging" / "stg_flights.sql"
SOURCES = {
    "real": PIPELINE / "data" / "raw" / "ontime_2025_01.csv",
    "checks": PIPELINE / "fixtures" / "flights_checks.csv",
    "zero": PIPELINE / "fixtures" / "flights_zero_eligible.csv",
}

# Pin the raw types staging depends on so every source reads the same way. The
# real file stores ArrDelay and the flags as decimals; the fixtures use whole
# numbers, which DuckDB would otherwise read as bigint.
RAW_TYPES = {
    "CRSArrTime": "varchar",
    "ArrDelay": "double",
    "Cancelled": "double",
    "Diverted": "double",
}


def connect(source: str) -> duckdb.DuckDBPyConnection:
    """In-memory connection with raw_flights and stg_flights over the given source."""
    csv = SOURCES[source]
    if not csv.exists():
        raise FileNotFoundError(f"Missing {csv}. See README 'Data' for where the BTS file goes.")

    con = duckdb.connect()
    con.read_csv(str(csv), header=True, dtype=RAW_TYPES).create_view("raw_flights")
    con.execute(STAGING_SQL.read_text(encoding="utf-8"))
    return con


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("file", nargs="?", help="path to a .sql file")
    parser.add_argument("--sql", help="inline SQL instead of a file")
    parser.add_argument("--source", choices=SOURCES, default="real")
    args = parser.parse_args()

    if not args.file and not args.sql:
        parser.error("give a .sql file or --sql")
    query = args.sql or Path(args.file).read_text(encoding="utf-8")

    # DuckDB draws result tables with box characters; Windows consoles default
    # to cp1252, which can't print them.
    sys.stdout.reconfigure(encoding="utf-8")

    try:
        con = connect(args.source)
    except FileNotFoundError as e:
        sys.exit(str(e))

    print(f"-- source: {args.source} ({SOURCES[args.source].relative_to(PIPELINE)})")
    # The comparison has a dozen columns; don't let DuckDB hide half of them.
    con.sql(query).show(max_rows=50, max_width=250)


if __name__ == "__main__":
    main()
