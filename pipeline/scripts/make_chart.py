"""Draw the README chart: time to leave between flights at the 10 busiest airports.

Reads hub_summary.sql (the bars) and hub_layover_curve.sql (the hover details)
over all of 2025, builds the chart as HTML and SVG, and screenshots it in light
and dark with a headless Chrome or Edge.

    docs/img/layover-by-airport-light.png
    docs/img/layover-by-airport-dark.png

Usage (from pipeline/, after fetch_bts.py 2025):
    python scripts/make_chart.py --fonts <folder with Inter and Geist .woff2 files>
    python scripts/make_chart.py --html chart.html     # also keep the interactive page

The README images use Inter for the title and Geist for the rest (both SIL Open
Font License). Without --fonts the page asks for them by name and falls back to
the system font.
"""

import argparse
import base64
import html
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from string import Template

from run_sql import PIPELINE, connect

REPO = PIPELINE.parent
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

# Layout, in CSS pixels. The PNG is twice this size.
WIDTH, HEIGHT, PLOT_HEIGHT = 1280, 640, 418
NAME_RIGHT = 286  # right edge of the airport names
BAR_LEFT, BAR_RIGHT, AXIS_MAX = 300, 1100, 150  # 0 to 150 minutes
FIRST_ROW, ROW_HEIGHT, BAR_HEIGHT = 34, 32, 18

THEMES = {
    "light": "--surface:#ffffff; --ink:#191919; --ink-2:#666666; --grid:#e7e7e7; "
    "--axis:#c2c2c2; --bar:#257de0; --hover:rgba(11,11,11,0.04);",
    "dark": "--surface:#191919; --ink:#efefef; --ink-2:#9c9c9c; --grid:#303030; "
    "--axis:#474747; --bar:#338ced; --hover:rgba(255,255,255,0.05);",
}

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
  html, body { margin: 0; background: var(--surface); color: var(--ink); }
  body { font-family: "Geist", system-ui, sans-serif; }
  .frame { width: ${width}px; height: ${height}px; overflow: hidden; }
  .card { box-sizing: border-box; padding: 34px 48px 26px; }
  h1 {
    margin: 0 0 10px; font: 540 30px/1.2 "Inter", system-ui, sans-serif;
    font-variation-settings: "opsz" 32; letter-spacing: -0.01em;
  }
  .sub { margin: 0; font-size: 16.5px; line-height: 1.45; color: var(--ink-2); }
  .sub span { display: block; white-space: nowrap; }
  .plot { position: relative; margin: 16px -48px 0; height: ${plot_height}px; }
  .plot svg { position: absolute; inset: 0 auto auto 0; overflow: visible; }
  .foot { margin: 0; font-size: 12.5px; line-height: 1.5; color: var(--ink-2); }
  .grid { stroke: var(--grid); }
  .axis { stroke: var(--axis); }
  .tick, .label { fill: var(--ink-2); font-size: 13px; font-variant-numeric: tabular-nums; }
  .name { fill: var(--ink); font-size: 15.5px; }
  .code { fill: var(--ink-2); font-size: 13px; }
  .bar { fill: var(--bar); }
  .value { fill: var(--ink); font-size: 15px; font-weight: 550; }
  .hit { fill: transparent; }
  .row:hover .hit { fill: var(--hover); }
</style>
</head>
<body>
<div class="frame"><div class="card">
  <h1 id="title">$title</h1>
  <p class="sub" id="sub">$sub</p>
  <div class="plot">$svg</div>
  <p class="foot">$foot</p>
</div></div>
</body>
</html>
""")


def query(con, sql_file: str) -> list[dict]:
    rel = con.sql((SQL_DIR / sql_file).read_text(encoding="utf-8"))
    return [dict(zip(rel.columns, row, strict=True)) for row in rel.fetchall()]


def hours_minutes(minutes: int) -> str:
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours} hr {mins} min"
    return f"{hours} hr" if hours else f"{mins} min"


def x_for(minutes: float) -> float:
    return BAR_LEFT + minutes / AXIS_MAX * (BAR_RIGHT - BAR_LEFT)


def build_svg(airports: list[dict], curve: dict[tuple[str, int], dict]) -> str:
    """Bars sorted longest first, each with a hover note from the curve."""
    parts = []
    bottom = FIRST_ROW + ROW_HEIGHT * len(airports) + 4
    for tick in range(0, AXIS_MAX + 1, 30):
        x = x_for(tick)
        line_class = "axis" if tick == 0 else "grid"
        parts += [
            f'<line class="{line_class}" x1="{x:.1f}" y1="{FIRST_ROW - 8}" '
            f'x2="{x:.1f}" y2="{bottom}"/>',
            f'<text class="tick" x="{x:.1f}" y="{bottom + 20}" text-anchor="middle">{tick}</text>',
        ]
    parts += [
        f'<text class="label" x="{x_for(AXIS_MAX):.1f}" y="{bottom + 42}" text-anchor="end">'
        "Time between flights (minutes) \u2192</text>",
        f'<text class="label" x="{NAME_RIGHT}" y="{FIRST_ROW - 14}" text-anchor="end">'
        "Changing planes at</text>",
    ]

    for i, airport in enumerate(airports):
        code, minutes = airport["airport"], airport["shortest_layover_minutes"]
        middle = FIRST_ROW + i * ROW_HEIGHT + ROW_HEIGHT / 2
        top, end = middle - BAR_HEIGHT / 2, x_for(minutes)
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
            f'<rect class="hit" x="0" y="{middle - ROW_HEIGHT / 2:.1f}" '
            f'width="{WIDTH}" height="{ROW_HEIGHT}"/>',
            f'<text class="name" x="{NAME_RIGHT}" y="{middle + 5:.1f}" text-anchor="end">'
            f'{html.escape(NAMES.get(code, code))}<tspan class="code"> {code}</tspan></text>',
            # Anchored to zero, with a 4px rounded end.
            f'<path class="bar" d="M{BAR_LEFT},{top:.1f} H{end - 4:.1f} a4,4 0 0 1 4,4 '
            f'V{top + BAR_HEIGHT - 4:.1f} a4,4 0 0 1 -4,4 H{BAR_LEFT} Z"/>',
            f'<text class="value" x="{end + 8:.1f}" y="{middle + 5:.1f}">'
            f"{hours_minutes(minutes)}</text>",
            "</g>",
        ]
    return (
        f'<svg viewBox="0 0 {WIDTH} {PLOT_HEIGHT}" width="{WIDTH}" height="{PLOT_HEIGHT}" '
        f'role="img" aria-labelledby="title sub">{"".join(parts)}</svg>'
    )


def font_faces(fonts_dir: Path | None) -> str:
    """@font-face rules with Inter and Geist embedded, so the screenshot uses them."""
    if fonts_dir is None:
        return ""
    rules = []
    for family in ("Inter", "Geist"):
        matches = [p for p in sorted(fonts_dir.glob(f"{family}*.woff2")) if "Mono" not in p.name]
        if not matches:
            sys.exit(f"No {family} .woff2 file in {fonts_dir}")
        data = base64.b64encode(matches[0].read_bytes()).decode()
        rules.append(
            f'  @font-face {{ font-family: "{family}"; font-weight: 100 900; font-display: block;'
            f' src: url(data:font/woff2;base64,{data}) format("woff2"); }}'
        )
    return "\n".join(rules)


def load_data() -> tuple[list[dict], dict[tuple[str, int], dict], int]:
    """hub_summary rows, hub_layover_curve keyed by (airport, layover), and the flight count."""
    con = connect("year")
    summary = query(con, "hub_summary.sql")
    curve = {(r["airport"], r["layover_minutes"]): r for r in query(con, "hub_layover_curve.sql")}
    flights = con.sql("select count(*) from stg_flights").fetchall()[0][0]
    return summary, curve, flights


def build_page(data: tuple, faces: str, theme: str | None) -> str:
    """The chart as a page; theme pins light or dark, None follows the viewer."""
    summary, curve, flights = data
    airports = sorted(summary, key=lambda r: (-r["shortest_layover_minutes"], r["busiest_rank"]))
    buffer = summary[0]["buffer_minutes"]
    eligible = sum(r["eligible_arrivals"] for r in summary)
    out_of_20 = round(20 * (1 - float(summary[0]["max_below_buffer_share"])))

    title = "Changing planes? Here\u2019s how much time to leave between flights"
    sub = [
        f"Leave at least this much time and, out of 20 flights, {out_of_20} would have let you "
        "reach your next flight without rushing.",
        f"Based on {eligible / 1e6:.1f} million flights that landed at the "
        f"{len(summary)} busiest US airports in 2025.",
    ]
    foot = [
        f"Source: U.S. Bureau of Transportation Statistics on-time data for all {flights:,} "
        "flights in 2025. Cancelled and diverted flights aren\u2019t counted.",
        f"Not rushing = at least {buffer}\u00a0minutes from landing to your next flight\u2019s "
        "departure. Assumes your next flight left on time. Python, DuckDB, SQL \u00b7 "
        "Connection Window by Wineury Almonte",
    ]
    return PAGE.substitute(
        theme_attr=f' data-theme="{theme}"' if theme else "",
        title=html.escape(title),
        sub="".join(f"<span>{html.escape(line)}</span>" for line in sub),
        foot="<br>".join(html.escape(line) for line in foot),
        svg=build_svg(airports, curve),
        font_faces=faces,
        light=THEMES["light"],
        dark=THEMES["dark"],
        width=WIDTH,
        height=HEIGHT,
        plot_height=PLOT_HEIGHT,
    )


def find_browser(given: str | None) -> str:
    for candidate in [given] if given else BROWSERS:
        path = shutil.which(candidate) or (candidate if Path(candidate).exists() else None)
        if path:
            return path
    sys.exit("No Chrome or Edge found; pass its path with --browser")


def screenshot(browser: str, page: str, png: Path) -> None:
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
                f"--window-size={WIDTH},{HEIGHT}",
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
    parser.add_argument("--fonts", type=Path, help="folder with Inter and Geist .woff2 files")
    parser.add_argument("--browser", help="path to Chrome or Edge (found automatically)")
    parser.add_argument("--html", type=Path, help="also write the interactive page here")
    args = parser.parse_args()

    browser = find_browser(args.browser)
    faces = font_faces(args.fonts)
    data = load_data()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        png = OUT_DIR / f"layover-by-airport-{theme}.png"
        screenshot(browser, build_page(data, faces, theme), png)
        print(f"wrote {png.relative_to(REPO)}")
    if args.html:
        args.html.write_text(build_page(data, faces, None), encoding="utf-8")
        print(f"wrote {args.html}")


if __name__ == "__main__":
    main()
