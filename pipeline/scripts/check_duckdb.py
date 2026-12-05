"""Smoke check: open an in-memory DuckDB connection and run SELECT 1.

Run from the pipeline/ folder:  python scripts/check_duckdb.py
Exits non-zero if DuckDB is missing or the query does not return 1.
"""

import sys

try:
    import duckdb
except ImportError:
    sys.exit(
        "duckdb is not installed. Activate pipeline/.venv and run: pip install -r requirements.txt"
    )

result = duckdb.connect(":memory:").execute("SELECT 1").fetchone()
if result != (1,):
    sys.exit(f"Unexpected result from SELECT 1: {result!r}")

print(f"DuckDB {duckdb.__version__} OK: SELECT 1 -> {result[0]}")
