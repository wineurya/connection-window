"""Download and unpack BTS Reporting Carrier On-Time Performance months.

Each month lands in data/raw/ as bts_YYYY_MM.zip (as BTS ships it) and
ontime_YYYY_MM.csv (the one CSV inside, under a name this script picks). A zip
that is already there is not downloaded again. Both are git-ignored.

Usage (from pipeline/):
    python scripts/fetch_bts.py 2025               # all 12 months
    python scripts/fetch_bts.py 2025 --months 2 3  # just February and March
"""

import argparse
import hashlib
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

PIPELINE = Path(__file__).resolve().parent.parent
RAW = PIPELINE / "data" / "raw"
URL = (
    "https://transtats.bts.gov/PREZIP/"
    "On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{year}_{month}.zip"
)


def download(url: str, dest: Path, attempts: int = 4) -> None:
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=300) as response, part.open("wb") as out:
                shutil.copyfileobj(response, out)
            part.replace(dest)
            return
        except OSError as e:
            if attempt == attempts:
                raise
            print(f"  retrying ({e})", file=sys.stderr)
            time.sleep(5 * attempt)


def fetch(year: int, month: int) -> Path:
    zip_path = RAW / f"bts_{year}_{month:02d}.zip"
    csv_path = RAW / f"ontime_{year}_{month:02d}.csv"
    if not zip_path.exists():
        download(URL.format(year=year, month=month), zip_path)

    with zipfile.ZipFile(zip_path) as z:
        if z.testzip() is not None:
            raise ValueError(f"{zip_path.name} is damaged; delete it and run again")
        csvs = [i for i in z.infolist() if i.filename.lower().endswith(".csv")]
        if len(csvs) != 1:
            raise ValueError(
                f"{zip_path.name}: expected one CSV, found {[i.filename for i in csvs]}"
            )
        member = csvs[0]
        # Written under our own name, so nothing inside the zip picks the path.
        if not csv_path.exists() or csv_path.stat().st_size != member.file_size:
            with z.open(member) as src, csv_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)

    sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    size_mb = csv_path.stat().st_size / 1e6
    print(f"{zip_path.name}  sha256 {sha}  ->  {csv_path.name} ({size_mb:.0f} MB)")
    return csv_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("year", type=int)
    parser.add_argument("--months", type=int, nargs="+", default=list(range(1, 13)))
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    for month in args.months:
        fetch(args.year, month)


if __name__ == "__main__":
    main()
