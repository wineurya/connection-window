"""Data tests for the staging view and the comparison queries.

Fixture expectations are exact and match sql/README.md. The real-month tests
skip when the BTS CSV hasn't been downloaded (e.g. in CI).
"""

import pytest

from run_sql import PIPELINE, SOURCES, connect

SQL_DIR = PIPELINE / "sql"

needs_real = pytest.mark.skipif(
    not SOURCES["real"].exists(), reason="BTS Jan 2025 CSV not in data/raw/"
)


def run(sql_file: str, source: str) -> list[dict]:
    rel = connect(source).sql((SQL_DIR / sql_file).read_text(encoding="utf-8"))
    return [dict(zip(rel.columns, row, strict=True)) for row in rel.fetchall()]


def exclusions(row: dict) -> tuple[int, int, int]:
    return row["cancelled_count"], row["diverted_count"], row["missing_delay_count"]


# --- staging/stg_flights.sql --------------------------------------------------


@pytest.mark.parametrize("source", ["checks", "zero", pytest.param("real", marks=needs_real)])
def test_stg_flights_schema(source):
    # Every source has to stage to the same columns and types, or a query that
    # passes on the fixtures can still break on the real month.
    columns = connect(source).sql("describe stg_flights").fetchall()
    assert [(name, type_) for name, type_, *_ in columns] == [
        ("flight_date", "DATE"),
        ("origin_airport", "VARCHAR"),
        ("dest_airport", "VARCHAR"),
        ("scheduled_arrival_hhmm", "INTEGER"),
        ("arr_delay_minutes", "INTEGER"),
        ("is_cancelled", "BOOLEAN"),
        ("is_diverted", "BOOLEAN"),
    ]


# --- eligible_arrivals.sql ----------------------------------------------------


@pytest.mark.parametrize("source, expected", [("checks", 5), ("zero", 0)])
def test_eligible_arrivals(source, expected):
    assert run("eligible_arrivals.sql", source) == [{"eligible_arrivals": expected}]


# --- layover_comparison.sql ---------------------------------------------------


def test_comparison_boundary_cases():
    at_45, at_90 = run("layover_comparison.sql", "checks")

    assert at_45["layover_minutes"] == 45
    assert at_45["eligible_arrivals"] == 5
    assert at_45["below_buffer_count"] == 3
    assert at_45["below_buffer_share"] == pytest.approx(0.6)

    assert at_90["layover_minutes"] == 90
    assert at_90["eligible_arrivals"] == 5
    assert at_90["below_buffer_count"] == 1
    assert at_90["below_buffer_share"] == pytest.approx(0.2)

    for row in (at_45, at_90):
        assert exclusions(row) == (1, 1, 1)
        # 8, not 10: the CLT->ATL and RDU->CLT rows are off-route
        assert row["cohort_size"] == 8


def test_comparison_empty_cohort_is_unavailable_not_zero():
    rows = run("layover_comparison.sql", "zero")

    assert [row["layover_minutes"] for row in rows] == [45, 90]
    for row in rows:
        assert row["eligible_arrivals"] == 0
        assert row["below_buffer_count"] == 0
        assert row["below_buffer_share"] is None
        assert exclusions(row) == (1, 1, 1)


@needs_real
def test_comparison_real_month_invariants():
    at_45, at_90 = run("layover_comparison.sql", "real")

    assert at_45["eligible_arrivals"] == at_90["eligible_arrivals"] > 0
    assert at_45["below_buffer_count"] >= at_90["below_buffer_count"]
    for row in (at_45, at_90):
        assert row["cohort_size"] == row["eligible_arrivals"] + sum(exclusions(row))


@needs_real
def test_real_month_snapshot():
    # Pinned to the Jan 2025 file recorded in sql/README.md (SHA-256 there).
    # If BTS reissues the month these will move; re-check and update.
    assert run("eligible_arrivals.sql", "real") == [{"eligible_arrivals": 337}]

    at_45, at_90 = run("layover_comparison.sql", "real")
    assert (at_45["eligible_arrivals"], at_45["below_buffer_count"]) == (74, 10)
    assert (at_90["eligible_arrivals"], at_90["below_buffer_count"]) == (74, 4)
    assert exclusions(at_45) == (3, 0, 0)
