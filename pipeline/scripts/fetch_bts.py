"""Download BTS Reporting Carrier On-Time Performance months and store them as Parquet.

For each month:
    data/raw/bts_YYYY_MM.zip          the file as BTS ships it
    data/raw/ontime_YYYY_MM.csv       the one CSV inside, under a name this script picks
    data/parquet/ontime_YYYY_MM.parquet
                                      the same rows and columns, typed the way run_sql.py
                                      reads them; about 5% of the CSV's size

Steps already done are skipped. data/raw/ and data/parquet/ are git-ignored.

Every zip is checked against data/SHA256SUMS. A month that isn't listed yet is
added, so the repo records exactly which files the results came from.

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

import duckdb

from run_sql import RAW_TYPES

PIPELINE = Path(__file__).resolve().parent.parent
RAW = PIPELINE / "data" / "raw"
PARQUET = PIPELINE / "data" / "parquet"
SHA256SUMS = PIPELINE / "data" / "SHA256SUMS"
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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_sums() -> dict[str, str]:
    """File name -> SHA-256, from data/SHA256SUMS (the format `sha256sum -c` reads)."""
    if not SHA256SUMS.exists():
        return {}
    sums = {}
    for line in SHA256SUMS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, name = line.split(maxsplit=1)
            sums[name.strip()] = digest
    return sums


def check_hash(zip_path: Path) -> None:
    """Fail on a zip that doesn't match its recorded hash; record one that's new."""
    actual = sha256(zip_path)
    sums = read_sums()
    expected = sums.get(zip_path.name)
    if expected is None:
        sums[zip_path.name] = actual
        lines = [f"{digest}  {name}" for name, digest in sorted(sums.items())]
        SHA256SUMS.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"  recorded {zip_path.name} in {SHA256SUMS.name}")
    elif actual != expected:
        raise ValueError(
            f"{zip_path.name} doesn't match {SHA256SUMS.name} (got {actual}). "
            "BTS may have reissued the month; check it before updating the hash."
        )


def extract_csv(zip_path: Path, csv_path: Path) -> None:
    with zipfile.ZipFile(zip_path) as z:
        if z.testzip() is not None:
            raise ValueError(f"{zip_path.name} is damaged; delete it and run again")
        csvs = [i for i in z.infolist() if i.filename.lower().endswith(".csv")]
        if len(csvs) != 1:
            names = [i.filename for i in csvs]
            raise ValueError(f"{zip_path.name}: expected one CSV, found {names}")
        member = csvs[0]
        # Written under our own name, so nothing inside the zip picks the path.
        if not csv_path.exists() or csv_path.stat().st_size != member.file_size:
            with z.open(member) as src, csv_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def write_parquet(csv_path: Path, parquet_path: Path) -> None:
    types = ", ".join(f"'{column}': '{type_}'" for column, type_ in RAW_TYPES.items())
    part = parquet_path.with_name(parquet_path.name + ".part")
    duckdb.execute(
        # design-lint: ignore py/fstring-sql paths are ours; COPY TO takes no parameter
        f"copy (select * from read_csv('{csv_path.as_posix()}', header = true, "
        f"types = {{{types}}})) to '{part.as_posix()}' (format parquet, compression zstd)"
    )
    part.replace(parquet_path)


def fetch(year: int, month: int) -> Path:
    stem = f"{year}_{month:02d}"
    zip_path = RAW / f"bts_{stem}.zip"
    csv_path = RAW / f"ontime_{stem}.csv"
    parquet_path = PARQUET / f"ontime_{stem}.parquet"

    if not zip_path.exists():
        download(URL.format(year=year, month=month), zip_path)
    check_hash(zip_path)
    extract_csv(zip_path, csv_path)
    if not parquet_path.exists():
        write_parquet(csv_path, parquet_path)

    size_mb = parquet_path.stat().st_size / 1e6
    print(f"{zip_path.name}  ->  {csv_path.name}  ->  {parquet_path.name} ({size_mb:.0f} MB)")
    return parquet_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("year", type=int)
    parser.add_argument("--months", type=int, nargs="+", default=list(range(1, 13)))
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    PARQUET.mkdir(parents=True, exist_ok=True)
    for month in args.months:
        fetch(args.year, month)


if __name__ == "__main__":
    main()
