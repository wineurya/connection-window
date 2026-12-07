"""Data tests for the staging view and the comparison queries.

Fixture expectations are exact and match sql/README.md. The real-data tests
skip when the BTS CSVs haven't been downloaded (e.g. in CI).
"""

import functools

import pytest

from run_sql import PIPELINE, SOURCES, connect, has_source

SQL_DIR = PIPELINE / "sql"

needs_real = pytest.mark.skipif(
    not SOURCES["real"].exists(), reason="BTS Jan 2025 CSV not in data/raw/"
)
needs_year = pytest.mark.skipif(
    not has_source("year"), reason="BTS 2025 CSVs (all 12 months) not in data/raw/"
)


@functools.cache
def run(sql_file: str, source: str) -> list[dict]:
    # Cached: a full-year query reads about 3 GB of CSV, so each runs once per session.
    rel = connect(source).sql((SQL_DIR / sql_file).read_text(encoding="utf-8"))
    return [dict(zip(rel.columns, row, strict=True)) for row in rel.fetchall()]


def exclusions(row: dict) -> tuple[int, int, int]:
    return row["cancelled_count"], row["diverted_count"], row["missing_delay_count"]


# --- staging/stg_flights.sql --------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "checks",
        "zero",
        "hubs",
        pytest.param("real", marks=needs_real),
        pytest.param("year", marks=needs_year),
    ],
)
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


# --- hub_summary.sql and hub_layover_curve.sql ---------------------------------

TOP_TEN_FIXTURE = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ"]


def test_hub_summary_ranks_by_scheduled_arrivals():
    rows = run("hub_summary.sql", "hubs")

    # KKK is the 11th busiest; DDD to JJJ tie at 2 and go by airport code.
    assert [row["airport"] for row in rows] == TOP_TEN_FIXTURE
    assert [row["busiest_rank"] for row in rows] == list(range(1, 11))
    # AAA's 2024-12-31 row is outside the date range.
    assert [row["scheduled_arrivals"] for row in rows[:3]] == [20, 15, 3]
    for row in rows:
        assert row["scheduled_arrivals"] == row["eligible_arrivals"] + sum(exclusions(row))


def test_hub_summary_boundary_cases():
    aaa, bbb = run("hub_summary.sql", "hubs")[:2]

    # AAA delays: ten early, four on time, then 20, 21, 35, 36, 65, 66. A delay
    # that leaves exactly 25 minutes (20 at 45, 35 at 60, 65 at 90) is not tight.
    assert aaa["eligible_arrivals"] == 20
    assert exclusions(aaa) == (0, 0, 0)
    assert aaa["tight_share_at_45"] == pytest.approx(5 / 20)
    assert aaa["tight_share_at_60"] == pytest.approx(3 / 20)
    assert aaa["tight_share_at_90"] == pytest.approx(1 / 20)
    assert aaa["tight_share_at_120"] == 0
    # 1 of 20 is exactly the 5% target, which counts as meeting it.
    assert aaa["layover_for_target_minutes"] == 90

    # BBB: 12 eligible (ten early, 100, 200) and one of each exclusion. 5% of 12
    # is 0.6 arrivals, so the layover has to clear even the 200-minute delay.
    assert bbb["eligible_arrivals"] == 12
    assert exclusions(bbb) == (1, 1, 1)
    assert bbb["tight_share_at_120"] == pytest.approx(2 / 12)
    assert bbb["layover_for_target_minutes"] == 225


def test_hub_summary_no_eligible_arrivals_is_unavailable_not_zero():
    ccc = run("hub_summary.sql", "hubs")[2]

    assert ccc["airport"] == "CCC"
    assert ccc["eligible_arrivals"] == 0
    assert exclusions(ccc) == (3, 0, 0)
    for layover in (45, 60, 90, 120):
        assert ccc[f"tight_share_at_{layover}"] is None
    assert ccc["layover_for_target_minutes"] is None


def test_hub_curve_fixture():
    curve = {(r["airport"], r["layover_minutes"]): r for r in run("hub_layover_curve.sql", "hubs")}

    assert len(curve) == 10 * 151  # ten airports, every minute from 30 to 180
    expected_aaa = {30: 6, 44: 6, 45: 5, 60: 3, 89: 2, 90: 1, 120: 0, 180: 0}
    assert {m: curve[("AAA", m)]["tight_count"] for m in expected_aaa} == expected_aaa
    assert curve[("BBB", 180)]["tight_count"] == 1  # only the 200-minute delay
    assert curve[("CCC", 90)]["tight_share"] is None
    assert ("KKK", 90) not in curve


@pytest.mark.parametrize("source", ["hubs", pytest.param("year", marks=needs_year)])
def test_hub_curve_agrees_with_summary(source):
    summary = run("hub_summary.sql", source)
    curve = {(r["airport"], r["layover_minutes"]): r for r in run("hub_layover_curve.sql", source)}

    for row in summary:
        airport = row["airport"]
        assert curve[(airport, 30)]["busiest_rank"] == row["busiest_rank"]
        assert curve[(airport, 30)]["eligible_arrivals"] == row["eligible_arrivals"]
        for layover in (45, 60, 90, 120):
            assert curve[(airport, layover)]["tight_share"] == row[f"tight_share_at_{layover}"]
        # A longer layover never makes more arrivals tight.
        counts = [curve[(airport, m)]["tight_count"] for m in range(30, 181)]
        assert counts == sorted(counts, reverse=True)
        # The target layover is the first one at or under 5% (when it's on the curve).
        target = row["layover_for_target_minutes"]
        if target is not None and 31 <= target <= 180:
            assert curve[(airport, target)]["tight_share"] <= 0.05
            assert curve[(airport, target - 1)]["tight_share"] > 0.05


@needs_year
def test_year_snapshot():
    # Pinned to the 2025 files recorded in sql/README.md (SHA-256 there). If BTS
    # reissues a month these will move; re-check and update.
    rows = run("hub_summary.sql", "year")

    assert [(r["airport"], r["layover_for_target_minutes"]) for r in rows] == [
        ("ORD", 140),
        ("DEN", 124),
        ("DFW", 141),
        ("ATL", 109),
        ("PHX", 101),
        ("CLT", 117),
        ("LAX", 97),
        ("LAS", 101),
        ("SEA", 91),
        ("MCO", 127),
    ]
    assert sum(r["eligible_arrivals"] for r in rows) == 2_325_789
    atl = rows[3]
    assert (atl["scheduled_arrivals"], atl["eligible_arrivals"]) == (314_439, 308_795)
    assert exclusions(atl) == (4_752, 892, 0)
