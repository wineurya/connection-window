"""Run a SQL file against real BTS data or a synthetic fixture.

Each connection gets these views:
    raw_flights   the BTS file(s), CSV or Parquet, with the original columns
    stg_flights   sql/staging/stg_flights.sql on top of raw_flights
    int_hub_*     sql/intermediate/*.sql on top of stg_flights

Queries read stg_flights or the int_ views, so the same file runs unchanged
against any source.

Usage (from pipeline/):
    python scripts/run_sql.py sql/layover_comparison.sql                  # real Jan 2025 month
    python scripts/run_sql.py sql/layover_comparison.sql --source checks  # boundary-case fixture
    python scripts/run_sql.py sql/layover_comparison.sql --source zero    # empty-cohort fixture
    python scripts/run_sql.py sql/hub_summary.sql --source year           # all of 2025
    python scripts/run_sql.py sql/hub_summary.sql --source hubs           # hub fixture
    python scripts/run_sql.py sql/checks/stg_flights_valid_fields.sql --source bad  # a data check
    python scripts/run_sql.py --sql "describe stg_flights"                # one-off query
"""

import argparse
import sys
from pathlib import Path

import duckdb

PIPELINE = Path(__file__).resolve().parent.parent
STAGING_SQL = PIPELINE / "sql" / "staging" / "stg_flights.sql"
INTERMEDIATE_DIR = PIPELINE / "sql" / "intermediate"
SOURCES = {
    # Parquet copies of the BTS CSVs, written by fetch_bts.py.
    "real": PIPELINE / "data" / "parquet" / "ontime_2025_01.parquet",
    "year": PIPELINE / "data" / "parquet" / "ontime_2025_*.parquet",
    "checks": PIPELINE / "fixtures" / "flights_checks.csv",
    "zero": PIPELINE / "fixtures" / "flights_zero_eligible.csv",
    "hubs": PIPELINE / "fixtures" / "flights_hubs.csv",
    "bad": PIPELINE / "fixtures" / "flights_bad.csv",
}
# A source spelled as a pattern must match exactly this many files, so a missing
# month fails loudly instead of quietly shrinking the year.
EXPECTED_FILES = {"year": 12}

# Pin the raw types staging depends on so every source reads the same way. The
# real file stores ArrDelay and the flags as decimals; the fixtures use whole
# numbers, which DuckDB would otherwise read as bigint.
RAW_TYPES = {
    "CRSArrTime": "varchar",
    "ArrDelay": "double",
    "Cancelled": "double",
    "Diverted": "double",
}


def source_files(source: str) -> list[Path]:
    """The files behind a source: one path, or every match of its pattern."""
    pattern = SOURCES[source]
    return sorted(pattern.parent.glob(pattern.name))


def has_source(source: str) -> bool:
    """True when every file the source needs is there (all 12 months for the year)."""
    files = source_files(source)
    return len(files) == EXPECTED_FILES.get(source, 1)


def connect(source: str) -> duckdb.DuckDBPyConnection:
    """In-memory connection with raw_flights and stg_flights over the given source."""
    if not has_source(source):
        found = [f.name for f in source_files(source)]
        raise FileNotFoundError(
            f"Missing data for '{source}' ({SOURCES[source]}); found {found}. "
            "See README 'Data' for where the BTS files go."
        )

    con = duckdb.connect()
    files = [str(f) for f in source_files(source)]
    if SOURCES[source].suffix == ".parquet":
        raw = con.read_parquet(files)  # types were pinned when the Parquet was written
    else:
        raw = con.read_csv(files, header=True, dtype=RAW_TYPES)
    raw.create_view("raw_flights")
    con.execute(STAGING_SQL.read_text(encoding="utf-8"))
    for sql_file in sorted(INTERMEDIATE_DIR.glob("*.sql")):
        con.execute(sql_file.read_text(encoding="utf-8"))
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
