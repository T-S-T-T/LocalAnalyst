"""Summarise every table in a DuckDB file: columns, types, nulls and the values they take.

    python data/profile_db.py --db data/vic.duckdb

Prints the summary and writes it to data/profile.txt. It holds counts and category values, not
individual rows, so it is safe to share. It is what you need to write a data dictionary and
evaluation questions without guessing what the codes mean.
"""

import argparse
from pathlib import Path

import duckdb

MAX_CATEGORIES = 25


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def profile(con: duckdb.DuckDBPyConnection) -> str:
    lines: list[str] = []
    for (table,) in con.execute("SHOW TABLES").fetchall():
        total = con.execute(f"SELECT count(*) FROM {quote(table)}").fetchone()[0]
        lines.append(f"\n=== {table}: {total:,} rows ===")
        for name, ctype, *_ in con.execute(f"DESCRIBE {quote(table)}").fetchall():
            q = quote(name)
            non_null, distinct = con.execute(
                f"SELECT count({q}), count(DISTINCT {q}) FROM {quote(table)}"
            ).fetchone()
            null_pct = 0 if total == 0 else round(100 * (total - non_null) / total)
            head = f"{name} [{ctype}] {null_pct}% null, {distinct:,} distinct"
            if 0 < distinct <= MAX_CATEGORIES:
                rows = con.execute(
                    f"SELECT {q}, count(*) FROM {quote(table)} WHERE {q} IS NOT NULL "
                    f"GROUP BY 1 ORDER BY 2 DESC, 1"
                ).fetchall()
                head += ": " + "; ".join(f"{v!r} ({n:,})" for v, n in rows)
            elif distinct and ctype not in ("VARCHAR", "BOOLEAN"):
                low, high = con.execute(f"SELECT min({q}), max({q}) FROM {quote(table)}").fetchone()
                head += f", range {low} to {high}"
            elif distinct:
                sample = con.execute(
                    f"SELECT {q} FROM {quote(table)} WHERE {q} IS NOT NULL LIMIT 3"
                ).fetchall()
                head += ", e.g. " + ", ".join(repr(s[0])[:40] for s in sample)
            lines.append(head)
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", type=Path, default=Path("data/vic.duckdb"))
    parser.add_argument("--out", type=Path, default=Path("data/profile.txt"))
    args = parser.parse_args()
    con = duckdb.connect(str(args.db), read_only=True)
    text = profile(con)
    con.close()
    args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"\nWritten to {args.out}")


if __name__ == "__main__":
    main()
