"""Read-only DuckDB wrapper: the sandbox the agent runs queries in."""

import threading
from pathlib import Path

import duckdb
import yaml

from .validator import MAX_ROWS

MAX_CELL_CHARS = 40
MAX_DISTINCT_SHOWN = 12


def _cell(value) -> str:
    text = str(value)
    return text if len(text) <= MAX_CELL_CHARS else text[: MAX_CELL_CHARS - 3] + "..."


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _load_dictionary(path: str | Path | None) -> dict:
    if not path or not Path(path).exists():
        return {}
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return data.get("tables", {}) or {}


class Db:
    def __init__(self, path: str | Path, dictionary: str | Path | None = None):
        self.con = duckdb.connect(str(path), read_only=True)
        self.con.execute("SET memory_limit='2GB'")
        self.con.execute("SET enable_external_access=false")
        self.con.execute("SET lock_configuration=true")
        self.dictionary = _load_dictionary(dictionary)
        self.catalog: dict[str, set[str]] = {
            t: {c[0].lower() for c in self.con.execute(f"DESCRIBE {_quote(t)}").fetchall()}
            for (t,) in self.con.execute("SHOW TABLES").fetchall()
        }

    def columns(self, table: str) -> list[str]:
        """Column names of a table in the order the database stores them."""
        return [c[0].lower() for c in self.con.execute(f"DESCRIBE {_quote(table)}").fetchall()]

    def list_tables(self) -> str:
        lines = []
        for table in self.catalog:
            n = self.con.execute(f"SELECT count(*) FROM {_quote(table)}").fetchone()[0]
            about = self.dictionary.get(table, {}).get("description", "")
            lines.append(f"{table}: {n} rows. {about}".strip())
        return "\n".join(lines)

    def describe(self, table: str) -> str:
        if table not in self.catalog:
            raise ValueError(f"Unknown table '{table}'. Tables: {list(self.catalog)}")
        q = _quote(table)
        cols = self.con.execute(f"DESCRIBE {q}").fetchall()
        counts = self.con.execute(
            "SELECT count(*), " + ", ".join(f"count({_quote(c[0])})" for c in cols) + f" FROM {q}"
        ).fetchone()
        total = counts[0]
        notes = self.dictionary.get(table, {}).get("columns", {})

        lines = [f"table {table} ({total} rows)"]
        about = self.dictionary.get(table, {}).get("description")
        if about:
            lines.append(about)
        lines.append("columns:")
        for (name, ctype, *_), non_null in zip(cols, counts[1:], strict=True):
            nulls = 0 if total == 0 else round(100 * (total - non_null) / total)
            line = f"- {name} {ctype}, {nulls}% null"
            if ctype == "VARCHAR":
                vals = [
                    _cell(v[0])
                    for v in self.con.execute(
                        f"SELECT DISTINCT {_quote(name)} FROM {q} "
                        f"WHERE {_quote(name)} IS NOT NULL LIMIT {MAX_DISTINCT_SHOWN + 1}"
                    ).fetchall()
                ]
                if len(vals) <= MAX_DISTINCT_SHOWN:
                    line += f", values: {' | '.join(sorted(vals))}"
            if name in notes:
                line += f": {notes[name]}"
            lines.append(line)
        lines.append("sample rows:")
        for row in self.con.execute(f"SELECT * FROM {q} LIMIT 5").fetchall():
            lines.append(" | ".join(_cell(v) for v in row))
        return "\n".join(lines)

    def run(self, sql: str, timeout_s: float = 10) -> str:
        """Run one already-validated query. Raises ValueError with a message for the model."""
        cur = self.con.cursor()
        timer = threading.Timer(timeout_s, cur.interrupt)
        timer.start()
        try:
            rows = cur.execute(sql).fetchall()
            names = [d[0] for d in cur.description]
        except duckdb.InterruptException as err:
            raise ValueError(f"Query took longer than {timeout_s:g} s. Simplify it.") from err
        except duckdb.Error as err:
            raise ValueError(f"Database error: {err}") from err
        finally:
            timer.cancel()
        lines = [" | ".join(names)] + [" | ".join(_cell(v) for v in row) for row in rows]
        if len(rows) >= MAX_ROWS:
            lines.append(f"(showing the first {MAX_ROWS} rows only)")
        return "\n".join(lines)
