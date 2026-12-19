"""SQL validator: the first line of defence (the database sandbox is the real wall)."""

import difflib

import sqlglot
from sqlglot import exp

MAX_ROWS = 200

# Functions that read files, settings or other databases. Blocked by name prefix.
BLOCKED_FUNCTION_PREFIXES = (
    "READ_",
    "PARQUET_",
    "SNIFF_",
    "GLOB",
    "DUCKDB_",
    "PRAGMA_",
    "CURRENT_SETTING",
)


class SqlRejected(Exception):
    """Raised with a message the model can act on to repair its query."""


def _function_name(fn: exp.Func) -> str:
    return (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()).upper()


def check_sql(query: str, catalog: dict[str, set[str]], max_rows: int = MAX_ROWS) -> str:
    """Return a safe, row-capped version of query, or raise SqlRejected."""
    try:
        trees = sqlglot.parse(query, read="duckdb")
    except sqlglot.errors.ParseError as err:
        raise SqlRejected(f"SQL did not parse: {err}") from err
    if len(trees) != 1 or not isinstance(trees[0], exp.Query):
        raise SqlRejected("Send exactly one SELECT statement.")
    tree = trees[0]

    for fn in tree.find_all(exp.Func):
        if _function_name(fn).startswith(BLOCKED_FUNCTION_PREFIXES):
            raise SqlRejected(f"Function {_function_name(fn).lower()} is not allowed.")

    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise SqlRejected("Table functions are not allowed.")
        name = table.name.lower()
        if name not in catalog and name not in ctes:
            close = difflib.get_close_matches(name, list(catalog), n=3)
            raise SqlRejected(f"Unknown table '{name}'. Closest: {close or list(catalog)}")

    known = set().union(*catalog.values()) if catalog else set()
    known |= {a.alias.lower() for a in tree.find_all(exp.Alias)}
    for col in tree.find_all(exp.Column):
        if col.name.lower() not in known:
            close = difflib.get_close_matches(col.name.lower(), sorted(known), n=3)
            raise SqlRejected(f"Unknown column '{col.name}'. Closest: {close}")

    return f"SELECT * FROM ({tree.sql(dialect='duckdb')}) AS q LIMIT {max_rows}"
