"""Tests for the staging view, the data checks and every query.

Fixture expectations are exact and match sql/README.md. The real-data tests
skip when the BTS data hasn't been fetched (e.g. in CI).
"""

import functools

import pytest

from run_sql import PIPELINE, SOURCES, connect, has_source

SQL_DIR = PIPELINE / "sql"

needs_real = pytest.mark.skipif(
    not SOURCES["real"].exists(), reason="BTS Jan 2025 not in data/parquet/"
)
needs_year = pytest.mark.skipif(
    not has_source("year"), reason="BTS 2025 (all 12 months) not in data/parquet/"
)


@functools.cache
def run(sql_file: str, source: str) -> list[dict]:
    # Cached, so each query runs once per session however many tests read it.
    rel = connect(source).sql((SQL_DIR / sql_file).read_text(encoding="utf-8"))
    return [dict(zip(rel.columns, row, strict=True)) for row in rel.fetchall()]


def exclusions(row: dict) -> tuple[int, int, int]:
    return row["cancelled_count"], row["diverted_count"], row["missing_delay_count"]


# --- checks/*.sql -------------------------------------------------------------

ALL_SOURCES = [
    "checks",
    "zero",
    "hubs",
    pytest.param("real", marks=needs_real),
    pytest.param("year", marks=needs_year),
]
DATA_CHECKS = sorted((SQL_DIR / "checks").glob("*.sql"))


@pytest.mark.parametrize("check", DATA_CHECKS, ids=lambda path: path.stem)
@pytest.mark.parametrize("source", ALL_SOURCES)
def test_data_check_finds_nothing(source, check):
    # Each check returns the rows that break its rule, so a clean source returns none.
    assert run(f"checks/{check.name}", source) == []


def test_data_checks_catch_bad_rows():
    # A check is only worth running if it fires: flights_bad.csv has one bad row
    # per rule and one clean row.
    problems = run("checks/stg_flights_valid_fields.sql", "bad")
    assert sorted(row["problem"] for row in problems) == [
        "airport code is not three letters",
        "missing airport",
        "missing flight_date",
        "missing scheduled arrival",
        "missing status flag",
        "scheduled arrival is not a valid hhmm",
    ]
    flagged = run("checks/stg_flights_delay_only_when_completed.sql", "bad")
    assert sorted((row["is_cancelled"], row["is_diverted"]) for row in flagged) == [
        (False, True),
        (True, False),
    ]


@needs_year
def test_year_has_every_month():
    # Pinned to data/SHA256SUMS, like the snapshots below: one file per month,
    # no gaps, nothing outside 2025.
    months = connect("year").sql(
        "select month(flight_date) as month, count(*) as flights, min(flight_date) as first_day "
        "from stg_flights group by month order by month"
    )
    assert [(month, flights) for month, flights, _ in months.fetchall()] == [
        (1, 539_747),
        (2, 504_884),
        (3, 600_872),
        (4, 583_950),
        (5, 605_648),
        (6, 611_575),
        (7, 631_428),
        (8, 602_378),
        (9, 562_439),
        (10, 605_844),
        (11, 570_550),
        (12, 582_304),
    ]
    assert {first_day.year for _, _, first_day in months.fetchall()} == {2025}


# --- staging/stg_flights.sql --------------------------------------------------


@pytest.mark.parametrize("source", ALL_SOURCES)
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


def hub_curve(source: str) -> dict[tuple[str, int], dict]:
    """hub_layover_curve.sql keyed by (airport, layover_minutes)."""
    return {(r["airport"], r["layover_minutes"]): r for r in run("hub_layover_curve.sql", source)}


def test_hub_summary_ranks_by_scheduled_arrivals():
    rows = run("hub_summary.sql", "hubs")

    # KKK is the 11th busiest; DDD to JJJ tie at 2 and go by airport code.
    assert [row["airport"] for row in rows] == TOP_TEN_FIXTURE
    assert [row["busiest_rank"] for row in rows] == list(range(1, 11))
    # AAA's 2024-12-31 row is outside the date range.
    assert [row["scheduled_arrivals"] for row in rows[:3]] == [20, 15, 3]
    for row in rows:
        assert row["scheduled_arrivals"] == row["eligible_arrivals"] + sum(exclusions(row))


def test_hub_summary_shortest_layover():
    aaa, bbb = run("hub_summary.sql", "hubs")[:2]

    # AAA: 20 eligible, delays ten early, four on time, then 20, 21, 35, 36, 65, 66.
    # At 90 minutes only the 66 is below the buffer: 1 of 20 is exactly the 5%
    # target, which counts as meeting it. At 89 the 65 is below too.
    assert aaa["eligible_arrivals"] == 20
    assert exclusions(aaa) == (0, 0, 0)
    assert aaa["shortest_layover_minutes"] == 90

    # BBB: 12 eligible (ten early, 100, 200) and one of each exclusion. 5% of 12
    # is 0.6 arrivals, so the layover has to clear even the 200-minute delay.
    assert bbb["eligible_arrivals"] == 12
    assert exclusions(bbb) == (1, 1, 1)
    assert bbb["shortest_layover_minutes"] == 225


def test_hub_curve_boundary_cases():
    curve = hub_curve("hubs")

    assert len(curve) == 10 * 151  # ten airports, every minute from 30 to 180
    assert ("KKK", 90) not in curve
    # A delay that leaves exactly 25 minutes (20 at 45, 35 at 60, 65 at 90) is
    # not below the buffer; one minute less of layover and it is.
    expected_aaa = {30: 6, 44: 6, 45: 5, 59: 4, 60: 3, 89: 2, 90: 1, 120: 0, 180: 0}
    assert {m: curve[("AAA", m)]["below_buffer_count"] for m in expected_aaa} == expected_aaa
    assert curve[("AAA", 45)]["below_buffer_share"] == pytest.approx(5 / 20)
    assert curve[("BBB", 120)]["below_buffer_share"] == pytest.approx(2 / 12)
    assert curve[("BBB", 180)]["below_buffer_count"] == 1  # only the 200-minute delay


def test_hub_no_eligible_arrivals_is_unavailable_not_zero():
    ccc = run("hub_summary.sql", "hubs")[2]
    curve = hub_curve("hubs")

    assert ccc["airport"] == "CCC"
    assert ccc["eligible_arrivals"] == 0
    assert exclusions(ccc) == (3, 0, 0)
    assert ccc["shortest_layover_minutes"] is None
    for layover in (45, 90, 180):
        assert curve[("CCC", layover)]["below_buffer_count"] == 0
        assert curve[("CCC", layover)]["below_buffer_share"] is None


@pytest.mark.parametrize("source", ["hubs", pytest.param("year", marks=needs_year)])
def test_hub_curve_matches_summary(source):
    summary = run("hub_summary.sql", source)
    curve = hub_curve(source)

    for row in summary:
        airport = row["airport"]
        assert curve[(airport, 30)]["busiest_rank"] == row["busiest_rank"]
        assert curve[(airport, 30)]["eligible_arrivals"] == row["eligible_arrivals"]
        # A longer layover never leaves more arrivals below the buffer.
        counts = [curve[(airport, m)]["below_buffer_count"] for m in range(30, 181)]
        assert counts == sorted(counts, reverse=True)
        # The shortest layover is the first one at or under the target share
        # (checked when it falls inside the curve's range).
        shortest = row["shortest_layover_minutes"]
        target = float(row["max_below_buffer_share"])
        if shortest is not None and 31 <= shortest <= 180:
            assert curve[(airport, shortest)]["below_buffer_share"] <= target
            assert curve[(airport, shortest - 1)]["below_buffer_share"] > target


@pytest.mark.parametrize("source", ["hubs", pytest.param("year", marks=needs_year)])
def test_hub_daily_delays_add_up(source):
    # The dashboard draws one dot per row. Split by day, the arrivals must still
    # add up to the summary's eligible arrivals, with one row per day and delay.
    daily = run("hub_daily_delays.sql", source)
    summary = run("hub_summary.sql", source)

    assert sum(r["arrival_count"] for r in daily) == sum(r["eligible_arrivals"] for r in summary)
    assert len({(r["flight_date"], r["arr_delay_minutes"]) for r in daily}) == len(daily)
    assert all(r["arrival_count"] > 0 for r in daily)


@needs_year
def test_year_snapshot():
    # Pinned to the 2025 files in data/SHA256SUMS. If BTS reissues a month
    # these will move; re-check and update.
    rows = run("hub_summary.sql", "year")
    curve = hub_curve("year")

    assert [(r["airport"], r["shortest_layover_minutes"]) for r in rows] == [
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
    assert curve[("ATL", 45)]["below_buffer_count"] == 48_973
    assert curve[("ATL", 90)]["below_buffer_count"] == 20_218
    assert len(run("hub_daily_delays.sql", "year")) == 109_036
