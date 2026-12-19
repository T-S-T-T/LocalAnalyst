"""Scoring, statistics and the run loop, tested without a model."""

import importlib.util
import json
from pathlib import Path

import duckdb
import pytest

from localanalyst.db import Db
from localanalyst.evaluation import (
    answer_matches,
    bootstrap_ci,
    compare,
    execution_matches,
    format_report,
    gold_cells,
    load_questions,
    load_results,
    mcnemar_exact,
    run_eval,
    summarize,
)

from .conftest import scripted

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "eval" / "questions.jsonl"


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    """The real 5,000-row demo data, in a throwaway file."""
    spec = importlib.util.spec_from_file_location("make_demo_db", ROOT / "data/make_demo_db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = tmp_path_factory.mktemp("demo") / "demo.duckdb"
    con = duckdb.connect(str(path))
    con.execute(
        """CREATE TABLE crashes (crash_id INTEGER, year INTEGER, light_condition VARCHAR,
        road_geometry VARCHAR, speed_zone INTEGER, protective_equipment_used BOOLEAN,
        severity VARCHAR, hospitalised BOOLEAN)"""
    )
    con.executemany("INSERT INTO crashes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", module.make_rows())
    con.close()
    return Db(path)


def call(**kw) -> str:
    return json.dumps(kw)


def test_question_file_is_well_formed():
    rows = load_questions(QUESTIONS)
    assert len(rows) >= 75
    assert len({r["id"] for r in rows}) == len(rows)
    assert {r["split"] for r in rows} == {"dev", "test"}
    for r in rows:
        assert r["answerable"] == (r["gold_sql"] is not None)
        if not r["answerable"]:
            assert r["reason"]


def test_every_gold_query_runs_and_returns_values(demo_db):
    for r in load_questions(QUESTIONS):
        if r["answerable"]:
            values = gold_cells(demo_db, r["gold_sql"])
            assert values and all(v is not None for v in values), r["id"]


def test_the_2019_gold_count_matches_the_known_value(demo_db):
    year_2019 = next(r for r in load_questions(QUESTIONS) if "in 2019" in r["question"])
    assert gold_cells(demo_db, year_2019["gold_sql"]) == [621]


@pytest.mark.parametrize(
    ("answer", "gold", "expected"),
    [
        ("In 2019 there were 621 crashes.", [621], True),
        ("There were 1,234 crashes.", [1234], True),
        ("There were 620 crashes.", [621], False),
        ("About 23.4% of crashes.", [0.2342], True),  # percent of a fraction
        ("The share was 0.23.", [0.2342], True),  # rounded to the digits shown
        ("The share was 0.5.", [0.2342], False),
        ("Daylight has the most, with 2984.", ["Daylight", 2984], True),
        ("daylight has the most.", ["Daylight", 2984], False),  # a gold value is missing
        ("The weather is unknown.", [], False),
        ("Male drivers are most common.", ["Male"], True),
        ("Female drivers are most common.", ["Male"], False),  # whole words, not substrings
        ("Most are drivers.", ["Driver"], True),  # a plain plural still matches
        ("The 30-39 age group, with 85,135 people.", ["30-39", 85135], True),
    ],
)
def test_answer_matching(answer, gold, expected):
    assert answer_matches(answer, gold) is expected


def test_execution_matches_uses_the_last_query_that_ran(demo_db):
    gold = [621]
    good = ["SELECT 1", "SELECT year, count(*) FROM crashes GROUP BY year ORDER BY year"]
    assert execution_matches(demo_db, good, gold)
    assert not execution_matches(demo_db, ["SELECT count(*) FROM crashes"], gold)
    assert not execution_matches(demo_db, [], gold)
    assert not execution_matches(demo_db, ["DROP TABLE crashes"], gold)


def test_mcnemar_exact_known_values():
    assert mcnemar_exact([True] * 5 + [False], [False] * 5 + [False]) == (5, 0, 0.0625)
    assert mcnemar_exact([True, False], [True, False])[2] == 1.0
    assert mcnemar_exact([True] * 3 + [False] * 3, [False] * 3 + [True] * 3)[2] == 1.0


def test_bootstrap_ci_brackets_the_mean_and_shrinks_with_n():
    assert bootstrap_ci([1] * 20) == (1.0, 1.0)
    low, high = bootstrap_ci([1, 0] * 40)
    assert low < 0.5 < high and high - low < 0.25
    low2, high2 = bootstrap_ci([1, 0] * 10)
    assert high2 - low2 > high - low


def test_run_eval_scores_resumes_and_reports(demo_db, tmp_path):
    rows = {r["id"]: r for r in load_questions(QUESTIONS)}
    questions = [
        next(r for r in rows.values() if "in 2019" in r["question"]),
        next(r for r in rows.values() if r["category"] == "unanswerable"),
    ]
    chat = scripted(
        call(tool="run_sql", query="SELECT count(*) AS n FROM crashes WHERE year = 2019"),
        call(tool="final_answer", answer="In 2019 there were 621 crashes.", sql_used=[]),
        call(tool="cannot_answer", reason="No such column."),
    )
    out = tmp_path / "results.jsonl"
    records = run_eval(questions, demo_db, chat, "stub", out)
    assert [r["correct"] for r in records] == [True, True]
    assert records[0]["exec_match"] is True and records[0]["status"] == "answered"
    assert records[1]["status"] == "abstained"

    again = run_eval(questions, demo_db, scripted(), "stub", out)  # nothing left to run
    assert len(again) == 2 and len(load_results(out)) == 2

    text = format_report(summarize(records), "stub")
    assert "accuracy" in text and "unanswerable" in text


def test_a_confident_wrong_answer_is_counted_as_silent_wrong(demo_db, tmp_path):
    question = next(r for r in load_questions(QUESTIONS) if "in 2019" in r["question"])
    chat = scripted(
        call(tool="run_sql", query="SELECT count(*) AS n FROM crashes WHERE year = 2020"),
        call(tool="final_answer", answer="There were 1 crashes.", sql_used=[]),
    )
    (record,) = run_eval([question], demo_db, chat, "stub", tmp_path / "r.jsonl")
    assert record["correct"] is False
    assert record["status"] == "answered" and record["silent_wrong"] is True


def test_compare_pairs_by_question_id():
    a = [{"id": str(i), "correct": True} for i in range(6)]
    b = [{"id": str(i), "correct": i >= 6} for i in range(6)]
    result = compare(a, b)
    assert result["n"] == 6 and result["a_only"] == 6 and result["b_only"] == 0
    assert result["p"] == pytest.approx(0.03125)


def test_victorian_question_file_and_dictionary_are_consistent():
    import yaml

    rows = load_questions(ROOT / "eval" / "questions_vic.jsonl")
    assert len(rows) >= 90 and len({r["id"] for r in rows}) == len(rows)
    assert {r["category"] for r in rows} == {"lookup", "aggregation", "multistep", "unanswerable"}
    assert {r["split"] for r in rows} == {"dev", "test"}
    assert all(r["answerable"] == (r["gold_sql"] is not None) for r in rows)
    spec = yaml.safe_load((ROOT / "data" / "dictionary_vic.yaml").read_text(encoding="utf-8"))
    assert set(spec["tables"]) == {"accident", "person"}
    assert "severity" in spec["tables"]["accident"]["columns"]
    assert "inj_level" in spec["tables"]["person"]["columns"]


def test_an_alternative_accepted_answer_counts(demo_db):
    from localanalyst.agent import AgentResult
    from localanalyst.evaluation import score_record

    question = {
        "id": "x",
        "category": "aggregation",
        "split": "dev",
        "answerable": True,
        "question": "Most common light?",
        "gold_sql": "SELECT 'Daylight'",
        "alt_sql": "SELECT 'D'",
    }
    for answer, expected in (
        ("The most common is Daylight.", True),
        ("It is D.", True),
        ("Dusk.", False),
    ):
        result = AgentResult(status="answered", answer=answer)
        assert score_record(question, result, demo_db)["correct"] is expected


def test_rescore_applies_the_current_scorer_without_a_model(demo_db):
    from localanalyst.evaluation import rescore

    questions = [
        {
            "id": "q1",
            "category": "lookup",
            "split": "dev",
            "answerable": True,
            "question": "How many in 2019?",
            "gold_sql": "SELECT 621",
        },
    ]
    stored = [
        {
            "id": "q1",
            "status": "answered",
            "answer": "There were 621.",
            "sql": [],
            "executed": [],
            "steps": 2,
            "repairs": 0,
            "seconds": 1.0,
            "ungrounded": [],
            "correct": False,
        }
    ]
    (new,) = rescore(stored, questions, demo_db)
    assert new["correct"] is True
