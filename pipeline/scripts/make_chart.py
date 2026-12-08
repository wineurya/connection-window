"""Draw the README graphics from the 2025 results.

    docs/img/layover-by-airport-{light,dark}.png   time to leave, by airport
    docs/img/dashboard-{light,dark}.png            headline numbers, time to leave, every arrival
    docs/img/architecture-{light,dark}.png         how the pipeline fits together

The charts read hub_summary.sql, hub_layover_curve.sql and hub_daily_delays.sql
over all of 2025. Each graphic is built as HTML and SVG and screenshotted in
light and dark with a headless Chrome or Edge.

The look follows the design tokens of the author's portfolio: Inter 500 at 20/28
for titles and headline numbers, Geist 14/20 for everything else, recessed
surface trays with raised cells, a 4px spacing scale, and Tailwind 600 accents
(400 in dark).

Usage (from pipeline/, after fetch_bts.py 2025):
    python scripts/make_chart.py --fonts <folder with Inter and Geist .woff2 files>
    python scripts/make_chart.py --fonts <that folder> --fonts <folder with Garabato>
    python scripts/make_chart.py --html chart.html     # also keep the interactive chart

The dashboard is marked by hand after it is drawn: marker.js (the portfolio's
green marker) and marks.js run in the page and ring, swipe and write on it.
The handwriting is Garabato, the author's hand; without it the note falls back
to the system's cursive. Inter, Geist and Garabato are all under the SIL Open
Font License. Without --fonts the page asks for them by name.
"""

import argparse
import base64
import html
import math
import random
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from string import Template

from run_sql import PIPELINE, connect

REPO = PIPELINE.parent
SCRIPTS = PIPELINE / "scripts"
SQL_DIR = PIPELINE / "sql"
OUT_DIR = REPO / "docs" / "img"

NAMES = {
    "ATL": "Atlanta",
    "CLT": "Charlotte",
    "DEN": "Denver",
    "DFW": "Dallas/Fort Worth",
    "LAS": "Las Vegas",
    "LAX": "Los Angeles",
    "MCO": "Orlando",
    "ORD": "Chicago O\u2019Hare",
    "PHX": "Phoenix",
    "SEA": "Seattle",
}
BROWSERS = [
    "chrome",
    "google-chrome",
    "chromium",
    "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]

# Canvas sizes, in CSS pixels. The PNGs are twice this size.
WIDTH = 1280
CHART_HEIGHT = 600
DASHBOARD_HEIGHT = 780
ARCHITECTURE_SVG = 372
ARCHITECTURE_HEIGHT = 112 + ARCHITECTURE_SVG + 48

# The arrivals field: one layover, arrivals per day at each minute to spare.
FIELD_LAYOVER = 45
FIELD_RANGE = (-60, 100)  # minutes to spare on the x axis; arrivals outside are named, not drawn

# Portfolio design tokens (pf: src/styles/tokens.css), light and dark. --rushed and --calm
# are the dot pair: one step deeper than the 400s in dark, so both stay in the lightness
# band for chart marks on a dark surface and pass the colorblind checks.
THEMES = {
    "light": (
        "--bg: oklch(0.999 0.001 197.139); --surface: oklch(0.955 0 0); --cell: oklch(1 0 0); "
        "--ink: oklch(0 0 0); --muted: oklch(0.528 0 0); --border-soft: oklch(0.931 0 0); "
        "--accent: oklch(0.546 0.215 262.881); --rushed: oklch(0.646 0.194 41.116); "
        "--calm: oklch(0.546 0.215 262.881); "
        "--marker: var(--rushed); --mk-blend: multiply; --pencil: #737373;"
    ),
    "dark": (
        "--bg: oklch(0.145 0 0); --surface: oklch(0.226 0 0); --cell: oklch(0.2 0 0); "
        "--ink: oklch(0.948 0 0); --muted: oklch(0.76 0 0); --border-soft: oklch(0.269 0 0); "
        "--accent: oklch(0.714 0.143 254.624); --rushed: oklch(0.69 0.2 47); "
        "--calm: oklch(0.623 0.214 259.815); "
        "--marker: var(--rushed); --mk-blend: screen; --pencil: oklch(0.708 0 0);"
    ),
}

# Shared by every graphic: the two type tiers, trays, cells and chart marks.
BASE_CSS = """
  html, body { margin: 0; background: var(--bg); color: var(--ink); }
  body { font: 400 14px/20px "Geist", system-ui, sans-serif; }
  .frame { position: relative; width: ${width}px; height: ${height}px; overflow: hidden;
           box-sizing: border-box; padding: 40px 48px; }
  .display { margin: 0; font: 500 20px/28px "Inter", system-ui, sans-serif;
             font-variation-settings: "opsz" 32; letter-spacing: -0.15px; }
  .muted { color: var(--muted); } p { margin: 0; }
  /* Where a dot would part two labels, a small patch of the marker's hatching. */
  .sep { display: inline-block; width: 18px; height: 11px; margin: 0 9px;
         vertical-align: 0; }
  .tray { background: var(--surface); border-radius: 16px; padding: 20px; }
  svg { display: block; overflow: visible; }
  svg text { font-size: 14px; }
  .tick, .label, .code { fill: var(--muted); font-variant-numeric: tabular-nums; }
  .name, .value, .key { fill: var(--ink); } .value { font-weight: 600; }
  .grid { stroke: var(--border-soft); } .axis { stroke: var(--muted); stroke-opacity: .5; }
  .bar { fill: var(--accent); } .hit { fill: transparent; }
  .guide { stroke: var(--ink); stroke-dasharray: 3 3; }
  .dot { fill: var(--calm); } .dot.rushed { fill: var(--rushed); }
  /* Hand marks (marks.js). The marker multiplies into the page in light, as ink on
     paper does; in dark it screens, the same thing for light ink on dark paper, so
     the words under a swipe stay on top in both. */
  .marks { position: absolute; left: 0; top: 0; pointer-events: none;
           mix-blend-mode: var(--mk-blend); }
  .mk { fill: var(--marker); }
  .pen { fill: none; stroke: var(--pencil); stroke-width: 1.2; stroke-linecap: round;
         stroke-linejoin: round; }
  .hand { font: 400 18px "Garabato", cursive; fill: var(--pencil); }
  .say { font: 400 16px "Garabato", cursive; fill: var(--pencil); }
  .hand.say-beside { font-size: 16px; }
  /* 5% each: a lone dot is a faint speck, and dots build up where days crowd together. */
  .grain { fill: var(--calm); fill-opacity: .05; } .grain.rushed { fill: var(--rushed); }
"""

PAGE = Template("""<!DOCTYPE html>
<html lang="en"$theme_attr>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connection Window: $title</title>
<style>
$font_faces
  :root { color-scheme: light; $light }
  @media (prefers-color-scheme: dark) {
    :root:where(:not([data-theme="light"])) { color-scheme: dark; $dark }
  }
  :root[data-theme="dark"] { color-scheme: dark; $dark }
$base_css
$page_css
</style>
</head>
<body><div class="frame">$body</div>
<script type="module">
$script
</script>
</body>
</html>
""")


def render_page(title: str, body: str, faces: str, theme: str | None, height: int, css="") -> str:
    """A full page around one graphic; theme pins light or dark, None follows the viewer."""
    return PAGE.substitute(
        theme_attr=f' data-theme="{theme}"' if theme else "",
        title=html.escape(title),
        font_faces=faces,
        light=THEMES["light"],
        dark=THEMES["dark"],
        base_css=Template(BASE_CSS).substitute(width=WIDTH, height=height),
        page_css=css,
        body=body,
        script=HAND_SCRIPT,
    )


# The marker engine and the marks, inlined so each page is one file. marker.js is
# the portfolio's own module; its exports are dropped to run it inline.
HAND_SCRIPT = re.sub(
    r"^export ", "", (SCRIPTS / "marker.js").read_text(encoding="utf-8"), flags=re.M
) + (SCRIPTS / "marks.js").read_text(encoding="utf-8")


def query(con, sql_file: str) -> list[dict]:
    rel = con.sql((SQL_DIR / sql_file).read_text(encoding="utf-8"))
    return [dict(zip(rel.columns, row, strict=True)) for row in rel.fetchall()]


def hours_minutes(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours} hr {mins} min"
    return f"{hours} hr" if hours else f"{mins} min"


# --- time to leave, by airport (bars) ------------------------------------------


@dataclass(frozen=True)
class BarLayout:
    """Where the airport bars go inside their SVG."""

    width: int
    name_right: int  # right edge of the airport names
    bar_left: int
    bar_right: int
    first_row: int
    row_height: int
    bar_height: int
    axis_max: int = 150  # minutes at bar_right

    def x(self, minutes: float) -> float:
        return self.bar_left + minutes / self.axis_max * (self.bar_right - self.bar_left)


CHART_BARS = BarLayout(WIDTH - 96, 230, 244, 1000, 28, 33, 16)
DASHBOARD_BARS = BarLayout(540, 172, 184, 430, 28, 27, 12)


def bars_svg(airports: list[dict], curve: dict[tuple[str, int], dict], at: BarLayout) -> str:
    """Bars sorted longest first, each with a hover note from the curve, and a
    note in the pen from the bottom right up to the longest: how much longer it
    is than the shortest."""
    parts = []
    bottom = at.first_row + at.row_height * len(airports) + 4
    for tick in range(0, at.axis_max + 1, 30):
        x = at.x(tick)
        line_class = "axis" if tick == 0 else "grid"
        parts += [
            f'<line class="{line_class}" x1="{x:.1f}" y1="{at.first_row - 8}" '
            f'x2="{x:.1f}" y2="{bottom}"/>',
            f'<text class="tick" x="{x:.1f}" y="{bottom + 20}" text-anchor="middle">{tick}</text>',
        ]
    parts += [
        f'<text class="label" x="{at.x(at.axis_max):.1f}" y="{bottom + 44}" text-anchor="end">'
        "Time between flights (minutes) \u2192</text>",
        f'<text class="label" x="{at.name_right}" y="{at.first_row - 14}" text-anchor="end">'
        "Changing planes at</text>",
    ]
    for i, airport in enumerate(airports):
        code, minutes = airport["airport"], airport["shortest_layover_minutes"]
        middle = at.first_row + i * at.row_height + at.row_height / 2
        top, end = middle - at.bar_height / 2, at.x(minutes)
        longest = ' id="longest"' if i == 0 else ""
        shares = "; ".join(
            f"{layover}-min: {curve[(code, layover)]['below_buffer_share']:.1%}"
            for layover in (45, 60, 90, 120)
        )
        note = (
            f"Changing planes at {NAMES.get(code, code)} ({code}): leave "
            f"{hours_minutes(minutes)}. {airport['eligible_arrivals']:,} flights landed there "
            f"in 2025. Share that would have left you rushing on a layover of {shares}. "
            f"Not counted: {airport['cancelled_count']:,} cancelled, "
            f"{airport['diverted_count']:,} diverted."
        )
        parts += [
            f'<g class="row"><title>{html.escape(note)}</title>',
            f'<rect class="hit" x="0" y="{middle - at.row_height / 2:.1f}" '
            f'width="{at.width}" height="{at.row_height}"/>',
            f'<text class="name" x="{at.name_right}" y="{middle + 5:.1f}" text-anchor="end">'
            f'{html.escape(NAMES.get(code, code))}<tspan class="code"> {code}</tspan></text>',
            # Anchored to zero, with a 4px rounded end.
            f'<path class="bar" d="M{at.bar_left},{top:.1f} H{end - 4:.1f} a4,4 0 0 1 4,4 '
            f'V{top + at.bar_height - 4:.1f} a4,4 0 0 1 -4,4 H{at.bar_left} Z"/>',
            f'<text class="value" x="{end + 8:.1f}" y="{middle + 5:.1f}"{longest}>'
            f"{hours_minutes(minutes)}</text>",
            "</g>",
        ]
    more = airports[0]["shortest_layover_minutes"] - airports[-1]["shortest_layover_minutes"]
    shortest = NAMES.get(airports[-1]["airport"], airports[-1]["airport"])
    row = [at.first_row + i * at.row_height + at.row_height / 2 + 5 for i in range(len(airports))]
    parts += [
        f'<text class="hand" x="{at.width}" y="{row[-2]:.1f}" text-anchor="end">{more} min more'
        f'</text><text class="hand" x="{at.width}" y="{row[-1]:.1f}" text-anchor="end">'
        f"than {html.escape(shortest)}</text>",
        f'<path class="pen" data-pen="{at.width - 14} {row[-2] - 20:.1f}" data-pen-to="longest" '
        'data-bend="1"/>',
    ]
    height = bottom + 52
    return (
        f'<svg viewBox="0 0 {at.width} {height}" width="{at.width}" height="{height}" '
        f'role="img" aria-label="Time to leave between flights, by airport">{"".join(parts)}</svg>'
    )


# --- every day on one layover, as a grainy field --------------------------------


def minus(n: int) -> str:
    return str(n).replace("-", "\u2212")


def field_svg(daily: list[tuple[date, int, int]], buffer: int, width: int, height: int) -> str:
    """Arrivals per day at each minute to spare on a FIELD_LAYOVER-minute layover.

    One faint dot per day and minute, placed at that day's count, so busy and
    quiet days spread the field and common counts build up darker. BTS reports
    whole minutes, so each dot is spread at random across its own minute;
    otherwise every minute would be a column. Rushed minutes are orange.
    """
    low, high = FIELD_RANGE
    per_minute: dict[int, list[int]] = {spare: [] for spare in range(low, high + 1)}
    total = rushed = too_late = too_early = 0
    for _, delay, count in daily:
        spare = FIELD_LAYOVER - delay
        total += count
        rushed += count if spare < buffer else 0
        if spare < low:
            too_late += count
        elif spare > high:
            too_early += count
        else:
            per_minute[spare].append(count)
    y_max = math.ceil(max(max(c) for c in per_minute.values() if c) / 50) * 50

    left, right, top, base = 36, width, 52, height - 76

    def x_for(spare: float) -> float:
        return left + (spare - low + 0.5) / (high - low + 1) * (right - left)

    def y_for(arrivals: float) -> float:
        return base - arrivals / y_max * (base - top)

    split = x_for(buffer - 0.5)  # rushed minutes end at buffer - 1
    parts = ['<text class="label" x="0" y="36">Arrivals per day</text>']
    for n in range(0, y_max + 1, 50):
        y = y_for(n)
        parts += [
            f'<line class="{"axis" if n == 0 else "grid"}" x1="{left}" y1="{y:.1f}" '
            f'x2="{right}" y2="{y:.1f}"/>',
            f'<text class="tick" x="{left - 8}" y="{y + 5:.1f}" text-anchor="end">{n}</text>',
        ]
    for spare in range(low + 30, high, 30):
        x = x_for(spare)
        parts += [
            f'<line class="grid" x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{base}"/>',
            f'<text class="tick" x="{x:.1f}" y="{base + 22}" text-anchor="middle">'
            f"{minus(spare)}</text>",
        ]

    rng = random.Random(FIELD_LAYOVER)  # fixed seed: the same picture every run
    groups: dict[bool, list[str]] = {True: [], False: []}
    for spare, counts in per_minute.items():
        for count in counts:
            cx = x_for(spare + rng.uniform(-0.45, 0.45))
            groups[spare < buffer].append(f'<circle cx="{cx:.1f}" cy="{y_for(count):.1f}" r="1"/>')
    parts += [
        f'<g class="grain">{"".join(groups[False])}</g>',
        f'<g class="grain rushed">{"".join(groups[True])}</g>',
    ]

    # The pen's margin note, with an arrow down into the rushed dots.
    one_in = round(total / rushed)
    about = "nearly" if rushed / total < 1 / one_in else "over"
    note_x, note_y = x_for(low + 3), y_for(y_max * 0.6)
    parts += [
        f'<text class="hand" x="{note_x:.1f}" y="{note_y:.1f}">{about} 1 in {one_in} left rushed'
        "</text>",
        f'<path class="pen" data-pen="{x_for(low + 30):.1f} {note_y + 12:.1f} '
        f'{x_for(-5):.1f} {y_for(30):.1f}"/>',
    ]
    parts += [
        f'<line class="guide" x1="{split:.1f}" y1="{top - 8}" x2="{split:.1f}" y2="{base}"/>',
        f'<text class="label" x="{split - 8:.1f}" y="{top + 16}" text-anchor="end">'
        f"{buffer} min to spare</text>",
        f'<text class="label" x="{right}" y="{base + 46}" text-anchor="end">'
        f"Minutes to spare on a {FIELD_LAYOVER}-min layover \u2192</text>",
        f'<text class="label" x="0" y="{base + 70}">Not shown: {too_late:,} arrivals over '
        f"{FIELD_LAYOVER - low} min late, {too_early:,} over {abs(FIELD_LAYOVER - high)} min "
        "early</text>",
    ]
    # Legend: the words carry the meaning; the color repeats it.
    legend = [
        ("dot rushed", f"Rushed: {rushed:,} ({rushed / total:.1%})"),
        ("dot", f"Not rushed: {total - rushed:,} ({(total - rushed) / total:.1%})"),
    ]
    key_x = 0
    for dot_class, text in legend:
        parts += [
            f'<circle class="{dot_class}" cx="{key_x + 5}" cy="10" r="5"/>',
            f'<text class="key" x="{key_x + 16}" y="15">{text}</text>',
        ]
        key_x += 16 + 7.4 * len(text) + 24
    return (
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" '
        f'aria-label="Arrivals per day by minutes to spare on a {FIELD_LAYOVER}-minute layover, '
        f'rushed ones highlighted">{"".join(parts)}</svg>'
    )


def field_dots(daily: list[tuple[date, int, int]]) -> int:
    low, high = FIELD_RANGE
    return sum(1 for _, delay, _ in daily if low <= FIELD_LAYOVER - delay <= high)


# --- pages --------------------------------------------------------------------


def font_faces(font_dirs: list[Path]) -> str:
    """@font-face rules with the fonts embedded, so the screenshot uses them.
    Inter and Geist are required; Garabato, the hand, is used when it is there."""
    if not font_dirs:
        return ""
    rules = []
    for family, required in (("Inter", True), ("Geist", True), ("Garabato", False)):
        matches = [
            p for d in font_dirs for p in sorted(d.glob(f"{family}*.woff2")) if "Mono" not in p.name
        ]
        if not matches:
            if required:
                sys.exit(f"No {family} .woff2 file in {', '.join(map(str, font_dirs))}")
            print(f"No {family} font found; the hand falls back to the system's cursive")
            continue
        data = base64.b64encode(matches[0].read_bytes()).decode()
        rules.append(
            f'  @font-face {{ font-family: "{family}"; font-weight: 100 900; font-display: block;'
            f' src: url(data:font/woff2;base64,{data}) format("woff2"); }}'
        )
    return "\n".join(rules)


@dataclass(frozen=True)
class Results:
    summary: list[dict]
    curve: dict[tuple[str, int], dict]
    daily: list[tuple[date, int, int]]  # (day, arrival delay, eligible arrivals), all ten
    flights: int

    @property
    def by_layover(self) -> list[dict]:
        return sorted(
            self.summary, key=lambda r: (-r["shortest_layover_minutes"], r["busiest_rank"])
        )

    @property
    def buffer(self) -> int:
        return self.summary[0]["buffer_minutes"]

    @property
    def eligible(self) -> int:
        return sum(r["eligible_arrivals"] for r in self.summary)


def load_results() -> Results:
    con = connect("year")
    curve = {(r["airport"], r["layover_minutes"]): r for r in query(con, "hub_layover_curve.sql")}
    daily = [
        (r["flight_date"], r["arr_delay_minutes"], r["arrival_count"])
        for r in query(con, "hub_daily_delays.sql")
    ]
    flights = con.sql("select count(*) from stg_flights").fetchall()[0][0]
    return Results(query(con, "hub_summary.sql"), curve, daily, flights)


def build_chart(res: Results, faces: str, theme: str | None) -> str:
    """Time to leave between flights at each airport."""
    out_of_20 = round(20 * (1 - float(res.summary[0]["max_below_buffer_share"])))
    body = (
        '<h1 class="display">Changing planes? Here\u2019s how much time to leave between '
        "flights</h1>"
        '<p class="muted" style="margin-top: 4px">Leave at least this much time and, out of 20 '
        f"flights, {out_of_20} would have let you reach your next flight without rushing.</p>"
        f'<p class="muted">Based on {res.eligible / 1e6:.1f} million flights that landed at the '
        f"{len(res.summary)} busiest US airports in 2025.</p>"
        f'<div style="margin-top: 28px">{bars_svg(res.by_layover, res.curve, CHART_BARS)}</div>'
        '<p class="muted" style="margin-top: 8px">Source: U.S. Bureau of Transportation '
        f"Statistics on-time data, {res.flights:,} flights in 2025. Rushing = under "
        f"{res.buffer}\u00a0minutes from landing to your next flight\u2019s departure, "
        "assuming it left on time.</p>"
    )
    return render_page("Time to leave", body, faces, theme, CHART_HEIGHT)


DASHBOARD_CSS = """
  .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-top: 24px; }
  .panels { display: grid; grid-template-columns: 580px 1fr; gap: 12px; margin-top: 12px; }
  .panels svg { margin-top: 16px; }
"""


def build_dashboard(res: Results, faces: str, theme: str) -> str:
    longest, shortest = res.by_layover[0], res.by_layover[-1]
    at_45 = [res.curve[(r["airport"], 45)]["below_buffer_share"] for r in res.summary]
    kpis = [
        (f"{res.flights:,}", "flights in the 2025 BTS on-time data"),
        (
            hours_minutes(shortest["shortest_layover_minutes"]),
            f"{NAMES[shortest['airport']]}, the shortest time to leave",
        ),
        (
            hours_minutes(longest["shortest_layover_minutes"]),
            f"{NAMES[longest['airport']]}, the longest",
        ),
        (f"{min(at_45) * 100:.0f} to {max(at_45) * 100:.0f}%", "rushed on a 45-min layover"),
    ]
    # The share rushed is the figure the highlighter swipes.
    tiles = "".join(
        f'<div class="tray"><p class="display"><span{" data-mk=swipe" if "%" in value else ""}>'
        f"{html.escape(value)}</span></p>"
        f'<p class="muted">{html.escape(label)}</p></div>'
        for value, label in kpis
    )
    body = (
        '<p class="muted">Connection Window \u00b7 2025 results</p>'
        '<h1 class="display">How much time to leave between connecting flights</h1>'
        f'<div class="kpis">{tiles}</div>'
        '<div class="panels">'
        '<div class="tray"><p class="display">Time to leave between flights</p>'
        f'<p class="muted">So 19 of 20 arrivals leave at least {res.buffer} minutes</p>'
        f"{bars_svg(res.by_layover, res.curve, DASHBOARD_BARS)}</div>"
        f'<div class="tray"><p class="display">Minutes to spare on a {FIELD_LAYOVER}-minute '
        'layover</p><p class="muted">One dot per day and minute: '
        f"{field_dots(res.daily):,} dots, {res.eligible:,} arrivals</p>"
        f"{field_svg(res.daily, res.buffer, 552, 410)}</div>"
        "</div>"
        '<p class="muted" style="margin-top: 12px">Source: BTS on-time data, '
        f"{res.flights:,} flights in 2025. Cancelled and diverted flights aren\u2019t counted. "
        "Built with Python, DuckDB and SQL by Wineury Almonte.</p>"
    )
    return render_page("2025 results", body, faces, theme, DASHBOARD_HEIGHT, DASHBOARD_CSS)


ARCHITECTURE_CSS = """
  .strong { fill: var(--ink); font-weight: 600; } .soft { fill: var(--muted); }
"""


def node(cx: float, y: float, title: str, *lines: str) -> str:
    """A step: its name, and under it what it does."""
    text = [f'<text class="strong" x="{cx}" y="{y}" text-anchor="middle">{title}</text>']
    text += [
        f'<text class="soft" x="{cx}" y="{y + 20 * (i + 1)}" text-anchor="middle">'
        f"{html.escape(line)}</text>"
        for i, line in enumerate(lines)
    ]
    return "".join(text)


def pen_arrow(x1: float, y1: float, x2: float, y2: float, bend: float = 0.3, say: str = "") -> str:
    """An arrow in the pen, and what moves along it written on the line itself;
    marks.js draws both once the page is up."""
    words = f' data-say="{html.escape(say)}"' if say else ""
    return f'<path class="pen" data-pen="{x1} {y1} {x2} {y2}" data-bend="{bend}"{words}/>'


def pen_line(*segments: tuple[float, float, float, float]) -> str:
    """Plain pen lines with no head, for brackets; marks.js draws them."""
    spec = ";".join(" ".join(str(v) for v in seg) for seg in segments)
    return f'<path class="pen" data-pen-line="{spec}"/>'


def pen_box(x: float, y: float, w: float, h: float) -> str:
    """An unseen box that marks.js draws round in the pencil, by hand."""
    return f'<rect class="hit" data-pen-mk="box" x="{x}" y="{y}" width="{w}" height="{h}"/>'


def hand_note(x: float, y: float, words: str, anchor: str = "middle", size: int = 15) -> str:
    """Words in the author's hand, set on the page rather than along a line."""
    return (
        f'<text class="hand" x="{x}" y="{y}" text-anchor="{anchor}" '
        f'style="font-size: {size}px">{html.escape(words)}</text>'
    )


def build_architecture(faces: str, theme: str) -> str:
    """The pipeline on one line, after Joseph Machado's data engineering project
    template (github.com/josephmachado/data_engineering_project_template): each step
    in a box drawn in the pencil, the word for what moves written over the arrow to
    the next, and one branch off the line for the first check. His box round the
    part that runs together becomes a bracket over it, and a second bracket under
    the line says what checks all of it, so no frame sits in a frame. The words are
    in the hand, the way a graphic score labels its lines (Bergstrom-Nielsen,
    are.na 2807674)."""
    steps = [  # name, what it does
        ("BTS on-time data", "every US flight"),
        ("fetch_bts.py", "download, verify"),
        ("data/parquet", "169 MB"),
        ("stg_flights", "typed, renamed"),
        ("int_hub_*", "10 busiest hubs"),
        ("hub queries", "3 result tables"),
        ("make_chart.py", "the graphics"),
    ]
    moves = ["12 ZIPs", "Parquet", "read", "top 10", "by delay", "drawn"]
    w, gap, top, h = 120, 56, 90, 56
    step = w + gap
    parts = []
    for i, (name, does) in enumerate(steps):
        x = i * step
        parts += [pen_box(x, top, w, h), node(x + w / 2, top + 24, name, does)]
    for i, word in enumerate(moves):
        x = i * step + w
        parts += [
            pen_arrow(x + 8, top + h / 2, x + gap - 8, top + h / 2, 0.1),
            hand_note(x + gap / 2, top - 8, word),
        ]
    # The bracket over the steps DuckDB runs, with what they have in common.
    x0, x1 = 3 * step - 6, 5 * step + w + 6
    parts += [
        pen_line((x0, 58, x0, 48), (x0, 48, x1, 48), (x1, 48, x1, 58)),
        hand_note((x0 + x1) / 2, 36, "all in DuckDB, in memory", size=16),
    ]
    # The branch off the line: the first check, on one route.
    bx = 3 * step + w / 2
    parts += [
        pen_arrow(bx, top + h + 10, bx, 230, -0.1),
        hand_note(bx + 10, 202, "one route", "start"),
        pen_box(bx - 72, 236, 144, h),
        node(bx, 260, "layover_comparison", "the first check"),
    ]
    # What comes after the graphics.
    ex = 6 * step + w / 2
    parts += [
        pen_arrow(ex, top + h + 10, ex, 210, 0.3),
        hand_note(ex, 232, "next: a page to"),
        hand_note(ex, 252, "compare two fares"),
    ]
    # The bracket under it all: what checks it.
    parts += [
        pen_line((0, 316, 0, 326), (0, 326, 1176, 326), (1176, 326, 1176, 316)),
        hand_note(
            588, 354, "all of it checked by 32 tests and SQL data checks, on every push", size=16
        ),
    ]
    body = (
        '<p class="muted">Connection Window<span class="sep" data-mk="hatch"></span>'
        "How the pipeline works</p>"
        '<h1 class="display">From raw BTS files to the results</h1>'
        f'<svg width="1184" height="{ARCHITECTURE_SVG}" style="margin-top: 24px">'
        f"{''.join(parts)}</svg>"
    )
    return render_page("Architecture", body, faces, theme, ARCHITECTURE_HEIGHT, ARCHITECTURE_CSS)


# --- rendering ----------------------------------------------------------------


def find_browser(given: str | None) -> str:
    for candidate in [given] if given else BROWSERS:
        path = shutil.which(candidate) or (candidate if Path(candidate).exists() else None)
        if path:
            return path
    sys.exit("No Chrome or Edge found; pass its path with --browser")


def screenshot(browser: str, page: str, png: Path, height: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        page_path = Path(tmp) / "chart.html"
        page_path.write_text(page, encoding="utf-8")
        subprocess.run(
            [
                browser,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=2",
                f"--window-size={WIDTH},{height}",
                "--virtual-time-budget=3000",
                f"--screenshot={png}",
                page_path.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--fonts",
        type=Path,
        action="append",
        default=[],
        help="folder with Inter, Geist or Garabato .woff2 files (repeat for more folders)",
    )
    parser.add_argument("--browser", help="path to Chrome or Edge (found automatically)")
    parser.add_argument("--html", type=Path, help="also write the interactive chart here")
    args = parser.parse_args()

    browser = find_browser(args.browser)
    faces = font_faces(args.fonts)
    res = load_results()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        pages = [
            ("layover-by-airport", build_chart(res, faces, theme), CHART_HEIGHT),
            ("dashboard", build_dashboard(res, faces, theme), DASHBOARD_HEIGHT),
            ("architecture", build_architecture(faces, theme), ARCHITECTURE_HEIGHT),
        ]
        for name, page, height in pages:
            png = OUT_DIR / f"{name}-{theme}.png"
            screenshot(browser, page, png, height)
            print(f"wrote {png.relative_to(REPO)}")
    if args.html:
        args.html.write_text(build_chart(res, faces, None), encoding="utf-8")
        print(f"wrote {args.html}")


if __name__ == "__main__":
    main()
