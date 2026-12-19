"""Download the Victorian road crash CSVs and build a DuckDB file the agent can read.

    python data/fetch_vic_crashes.py
    python data/fetch_vic_crashes.py --accident C:\\path\\ACCIDENT.csv --person C:\\path\\PERSON.csv

Source: Victoria road crash data, Department of Transport and Planning, licensed CC BY 4.0
(https://opendata.transport.vic.gov.au/dataset/victoria-road-crash-data).

Tables written to data/vic.duckdb: `accident` (one row per crash) and `person` (one row per
person involved, joined on accident_no). Column names are lower-cased by DuckDB. Nothing else is
cleaned, so what the agent sees is what the publisher released.

If a download fails, open the dataset page, download the Accident and Person CSV files in a
browser, and pass them with --accident and --person.
"""

import argparse
import sys
import urllib.request
from pathlib import Path

import duckdb

DATASET = "https://opendata.transport.vic.gov.au/dataset/bb77800e-1857-4edc-bf9e-e188437a1c8e"
SOURCES = {
    "accident": [
        f"{DATASET}/resource/20772c1a-8b19-424a-a733-eb84f725f611/download/accident.csv",
        "https://vicroadsopendatastorehouse.vicroads.vic.gov.au/opendata/Road_Safety/ACCIDENT.csv",
    ],
    "person": [
        f"{DATASET}/resource/60c8fc0c-2806-40f3-bb33-5c52691120e8/download/person.csv",
        "https://vicroadsopendatastorehouse.vicroads.vic.gov.au/opendata/Road_Safety/PERSON.csv",
    ],
}


def download(name: str, dest: Path) -> bool:
    for url in SOURCES[name]:
        part = dest.with_suffix(".part")
        try:
            print(f"{name}: downloading {url}")
            request = urllib.request.Request(url, headers={"User-Agent": "localanalyst"})
            with urllib.request.urlopen(request, timeout=60) as r, part.open("wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            head = part.read_bytes()[:400].lower()
            if b"accident_no" not in head:
                raise ValueError("file does not look like the crash CSV (no ACCIDENT_NO header)")
            part.replace(dest)
            return True
        except Exception as err:
            print(f"  failed: {err}")
            part.unlink(missing_ok=True)
    return False


def load_table(con: duckdb.DuckDBPyConnection, name: str, path: Path) -> int:
    for encoding in ("utf-8", "latin-1"):
        try:
            con.execute(f"DROP TABLE IF EXISTS {name}")
            con.execute(
                f"CREATE TABLE {name} AS SELECT * FROM read_csv(?, header = true, "
                f"normalize_names = true, sample_size = -1, encoding = '{encoding}')",
                [str(path)],
            )
            break
        except duckdb.Error as err:
            if encoding == "latin-1":
                raise
            print(f"{name}: not readable as {encoding} ({err}); trying latin-1")
    columns = [c[0] for c in con.execute(f"DESCRIBE {name}").fetchall()]
    if "accident_no" not in columns:
        raise SystemExit(f"{path} has no ACCIDENT_NO column; columns are {columns}")
    return con.execute(f"SELECT count(*) FROM {name}").fetchone()[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--accident", type=Path, help="ACCIDENT.csv you already downloaded")
    parser.add_argument("--person", type=Path, help="PERSON.csv you already downloaded")
    parser.add_argument("--raw", type=Path, default=Path("data/raw"), help="download folder")
    parser.add_argument("--out", type=Path, default=Path("data/vic.duckdb"))
    args = parser.parse_args()

    args.raw.mkdir(parents=True, exist_ok=True)
    paths = {"accident": args.accident, "person": args.person}
    for name, given in paths.items():
        if given is None:
            given = args.raw / f"{name}.csv"
            if not given.exists() and not download(name, given):
                print(
                    f"\nCould not download {name}. Download the Accident and Person CSV files "
                    f"from\n  https://opendata.transport.vic.gov.au/dataset/victoria-road-crash-data"
                    f"\nthen run this script again with --accident and --person.",
                    file=sys.stderr,
                )
                return 1
        paths[name] = given

    args.out.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(args.out))
    for name, path in paths.items():
        print(f"{name}: {load_table(con, name, path):,} rows from {path}")
    con.close()
    print(f"\nWrote {args.out}. Next: python data/profile_db.py --db {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
