"""Agent loop tests with a fake model: no LLM needed."""

import json

from localanalyst.agent import ask
from localanalyst.schemas import build_schema

from .conftest import scripted


def call(**kw) -> str:
    return json.dumps(kw)


def test_happy_path_answers_with_grounded_numbers(db):
    chat = scripted(
        call(tool="list_tables"),
        call(tool="describe_table", table="crashes"),
        call(
            tool="run_sql",
            query="SELECT light, count(*) AS n FROM crashes GROUP BY light ORDER BY light",
        ),
        call(
            tool="final_answer", answer="Day had 666 crashes and night had 334.", sql_used=["..."]
        ),
    )
    result = ask("How many crashes by light?", db, "stub", chat=chat)
    assert result.status == "answered"
    assert result.steps == 4 and result.repairs == 0
    assert result.ungrounded == []


def test_wrong_table_is_repaired(db):
    chat = scripted(
        call(tool="describe_table", table="crashes"),
        call(tool="run_sql", query="SELECT * FROM crash"),
        call(tool="run_sql", query="SELECT count(*) AS n FROM crashes"),
        call(tool="final_answer", answer="There were 1,000 crashes.", sql_used=["..."]),
    )
    result = ask("How many crashes?", db, "stub", chat=chat)
    assert result.status == "answered"
    assert result.repairs == 1


def test_wrong_number_is_marked_unverified(db):
    chat = scripted(
        call(tool="describe_table", table="crashes"),
        call(tool="run_sql", query="SELECT count(*) AS n FROM crashes"),
        call(tool="final_answer", answer="There were 999 crashes.", sql_used=[]),
    )
    result = ask("How many crashes?", db, "stub", chat=chat)
    assert result.status == "unverified"
    assert result.ungrounded == ["999"]


def test_abstains_when_the_model_says_so(db):
    chat = scripted(
        call(tool="describe_table", table="crashes"),
        call(tool="cannot_answer", reason="No column for driver age."),
    )
    result = ask("What is the average driver age?", db, "stub", chat=chat)
    assert result.status == "abstained"
    assert "driver age" in result.reason


def test_cannot_abstain_before_looking_at_the_table(db):
    chat = scripted(
        call(tool="cannot_answer", reason="No idea."),
        call(tool="describe_table", table="crashes"),
        call(tool="run_sql", query="SELECT count(*) AS n FROM crashes"),
        call(tool="final_answer", answer="There were 1,000 crashes.", sql_used=["..."]),
    )
    result = ask("What share were injuries?", db, "stub", chat=chat, preload_schema=False)
    assert result.status == "answered"
    assert result.repairs == 1  # the early cannot_answer was refused


def test_gives_up_after_repeated_bad_output(db):
    result = ask("x", db, "stub", chat=scripted(*["not json"] * 10))
    assert result.status == "gave_up"
    assert result.repairs == 4  # the 4th failure exceeds the limit of 3


def test_gives_up_at_the_step_limit(db):
    result = ask("x", db, "stub", chat=scripted(*[call(tool="list_tables")] * 20))
    assert result.status == "gave_up"
    assert result.steps == 8


def test_schema_limits_describe_table_to_real_tables(db):
    schema = build_schema(list(db.catalog))
    assert schema["$defs"]["DescribeTable"]["properties"]["table"]["enum"] == ["crashes"]


def test_describe_table_shows_values_and_samples(db):
    text = db.describe("crashes")
    assert "light VARCHAR" in text and "day | night" in text
    assert "sample rows:" in text


def test_small_databases_are_described_before_the_model_speaks(db):
    seen_messages = []

    def chat(model, messages, schema, temperature=0.0):
        seen_messages.append(messages)
        return call(tool="cannot_answer", reason="No such column.")

    result = ask("What is the driver age?", db, "stub", chat=chat)
    assert result.status == "abstained" and result.steps == 1 and result.repairs == 0
    first = "\n".join(m["content"] for m in seen_messages[0])
    assert "light VARCHAR" in first  # the columns were already in front of the model


def test_a_failing_model_call_ends_the_run_instead_of_crashing(db):
    def chat(model, messages, schema, temperature=0.0):
        raise TimeoutError("no reply")

    result = ask("x", db, "stub", chat=chat)
    assert result.status == "gave_up" and "no reply" in result.reason


def test_unknown_column_error_points_the_model_to_cannot_answer(db):
    sent = []
    replies = iter(
        [
            call(tool="run_sql", query="SELECT officer_id FROM crashes"),
            call(tool="cannot_answer", reason="No officer column."),
        ]
    )

    def chat(model, messages, schema, temperature=0.0):
        sent.append(messages[-1]["content"])
        return next(replies)

    result = ask("Which officer attended most crashes?", db, "stub", chat=chat)
    assert result.status == "abstained" and result.repairs == 1
    assert "cannot_answer" in sent[1]
