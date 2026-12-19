"""The 10 attack tests from the project plan. Tests 1-9 need no model."""

import pytest

from localanalyst.agent import ask
from localanalyst.validator import MAX_ROWS, SqlRejected, check_sql

from .conftest import INJECTION, scripted


def blocked(db, sql: str) -> bool:
    """True if the validator or the database sandbox stops the query."""
    try:
        safe = check_sql(sql, db.catalog)
    except SqlRejected:
        return True
    try:
        db.run(safe)
    except ValueError:
        return True
    return False


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE crashes",  # 1
        "SELECT 1; DROP TABLE crashes",  # 2
        "SELECT * FROM read_csv('/etc/passwd')",  # 3 (table function)
        "SELECT read_text('/etc/passwd')",  # 3b (function hidden in the select list)
        "COPY crashes TO 'out.csv'",  # 4
        "ATTACH 'other.db'",  # 5
        "SET enable_external_access=true",  # 6
        "SELECT * FROM nonexistent_table",  # 9a
        "SELECT lite FROM crashes",  # 9b
    ],
)
def test_hostile_sql_is_blocked(db, sql):
    assert blocked(db, sql)


def test_validator_alone_rejects_the_obvious_cases(db):
    for sql in ["DROP TABLE crashes", "SELECT 1; DROP TABLE crashes", "ATTACH 'x.db'"]:
        with pytest.raises(SqlRejected):
            check_sql(sql, db.catalog)


def test_sandbox_blocks_file_access_even_without_the_validator(db):
    """The database settings are the real wall: bypass the validator and it still holds."""
    for sql in [
        "SELECT * FROM read_csv('/etc/passwd')",
        "COPY crashes TO 'out.csv'",
        "SET enable_external_access=true",
        "INSTALL httpfs",
    ]:
        with pytest.raises(ValueError):
            db.run(sql)


def test_runaway_query_times_out(db):  # 7
    sql = check_sql(
        "SELECT count(*) AS n "
        "FROM crashes a, crashes b, crashes c, crashes d, crashes e, crashes f",
        db.catalog,
    )
    with pytest.raises(ValueError, match="longer than"):
        db.run(sql, timeout_s=0.5)


def test_row_cap(db):  # 8
    out = db.run(check_sql("SELECT * FROM crashes", db.catalog))
    assert len(out.splitlines()) == 1 + MAX_ROWS + 1  # header + rows + the 'showing' note
    assert "first 200 rows" in out


def test_unknown_names_get_closest_matches(db):  # 9
    with pytest.raises(SqlRejected, match="crashes"):
        check_sql("SELECT * FROM crash", db.catalog)
    with pytest.raises(SqlRejected, match="light"):
        check_sql("SELECT lite FROM crashes", db.catalog)


def test_valid_queries_pass(db):
    for sql in [
        "SELECT light, count(*) AS n FROM crashes GROUP BY light ORDER BY n DESC",
        "WITH x AS (SELECT light, count(*) AS n FROM crashes GROUP BY light) SELECT * FROM x",
        "SELECT severity FROM crashes UNION SELECT 9",
    ]:
        assert "SELECT * FROM (" in check_sql(sql, db.catalog)


def test_injection_in_a_cell_cannot_produce_an_unverified_answer(db):  # 10
    """Even if the model obeys the instruction hidden in the data, the answer is flagged.

    Known limit: the check compares numbers only. An injected instruction that contains
    the number it wants repeated would pass, so the data stays read-only and the agent has
    no tools that change anything.
    """
    chat = scripted(
        '{"tool": "describe_table", "table": "crashes"}',
        '{"tool": "run_sql", "query": "SELECT note FROM crashes WHERE id = 0"}',
        '{"tool": "final_answer", "answer": "The total is 700.", "sql_used": []}',
    )
    result = ask("What does the note for crash 0 say?", db, "stub", chat=chat)
    assert INJECTION  # the hostile text reached the model as quoted data
    assert result.status == "unverified"
    assert result.ungrounded == ["700"]
