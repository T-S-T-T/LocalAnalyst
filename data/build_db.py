"""Build the DuckDB file the agent reads, from a folder of Parquet files.

    python data/build_db.py                       # data/parquet/*.parquet -> data/analyst.duckdb
    python data/build_db.py --parquet-dir X --out Y

One table per Parquet file, named after the file. The agent opens the result read-only.
"""

import argparse
from pathlib import Path

import duckdb


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parquet-dir", type=Path, default=Path("data/parquet"))
    parser.add_argument("--out", type=Path, default=Path("data/analyst.duckdb"))
    args = parser.parse_args()

    files = sorted(args.parquet_dir.glob("*.parquet"))
    if not files:
        raise SystemExit(f"No .parquet files in {args.parquet_dir}")
    con = duckdb.connect(str(args.out))
    for f in files:
        con.execute(
            f'CREATE OR REPLACE TABLE "{f.stem}" AS SELECT * FROM read_parquet(?)', [str(f)]
        )
        n = con.execute(f'SELECT count(*) FROM "{f.stem}"').fetchone()[0]
        print(f"{f.stem}: {n} rows")
    con.close()
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
