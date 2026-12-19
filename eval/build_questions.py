"""Build eval/questions.jsonl for the demo database and check every gold query.

    python eval/build_questions.py

Gold answers are not stored. They are computed from `gold_sql` when you score a run, so the
file stays small and a change to the data shows up immediately. This script refuses to write
the file if a gold query fails, returns nothing, returns NULL, or if a "which one" question has
a tie for first place (a tie would make the expected answer ambiguous).
"""

import importlib.util
import json
import random
import sys
import tempfile
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
YEARS = range(2015, 2023)
SEVERITIES = ["Property damage", "Minor injury", "Serious injury", "Fatal"]
LIGHTS = ["Daylight", "Dusk or dawn", "Dark - lit", "Dark - unlit"]
ZONES = [40, 50, 60, 80, 100]
FATAL = "avg(CASE WHEN severity = 'Fatal' THEN 1.0 ELSE 0 END)"
SERIOUS = "avg(CASE WHEN severity IN ('Serious injury', 'Fatal') THEN 1.0 ELSE 0 END)"

QUESTIONS: list[dict] = []
TIE_CHECKS: dict[str, str] = {}


def add(category: str, question: str, gold_sql: str | None, reason: str | None = None) -> str:
    qid = f"{category[:4]}-{sum(q['category'] == category for q in QUESTIONS) + 1:02d}"
    row = {
        "id": qid,
        "category": category,
        "question": question,
        "gold_sql": gold_sql,
        "answerable": gold_sql is not None,
    }
    if reason:
        row["reason"] = reason
    QUESTIONS.append(row)
    return qid


def which(category, question, group, metric, where="", order="DESC", show_metric=False):
    cols = f"{group}, {metric} AS value" if show_metric else group
    base = f"FROM crashes {where} GROUP BY {group} ORDER BY {metric} {order}"
    qid = add(category, question, f"SELECT {cols} {base} LIMIT 1")
    TIE_CHECKS[qid] = f"SELECT {metric} {base} LIMIT 2"


def count(where: str) -> str:
    return f"SELECT count(*) FROM crashes WHERE {where}"


# ---- lookup: one filter, one count -------------------------------------------------------
for y in YEARS:
    add("lookup", f"How many crashes happened in {y}?", count(f"year = {y}"))
for s in SEVERITIES:
    add("lookup", f"How many crashes were recorded as '{s}'?", count(f"severity = '{s}'"))
for z in ZONES:
    add(
        "lookup", f"How many crashes happened in a {z} km/h speed zone?", count(f"speed_zone = {z}")
    )
add(
    "lookup",
    "How many crashes happened at an intersection?",
    count("road_geometry = 'Intersection'"),
)
add(
    "lookup",
    "How many crashes did not happen at an intersection?",
    count("road_geometry <> 'Intersection'"),
)
for light in LIGHTS:
    add(
        "lookup",
        f"How many crashes happened in '{light}' light conditions?",
        count(f"light_condition = '{light}'"),
    )

# ---- aggregation: group, rank, average, share --------------------------------------------
which("aggregation", "Which year had the most crashes?", "year", "count(*)")
which("aggregation", "Which year had the fewest crashes?", "year", "count(*)", order="ASC")
which(
    "aggregation",
    "Which year had the most fatal crashes?",
    "year",
    "count(*)",
    "WHERE severity = 'Fatal'",
)
which("aggregation", "Which light condition has the most crashes?", "light_condition", "count(*)")
which(
    "aggregation",
    "Which light condition has the most fatal crashes?",
    "light_condition",
    "count(*)",
    "WHERE severity = 'Fatal'",
)
which("aggregation", "What is the most common speed zone?", "speed_zone", "count(*)")
which("aggregation", "What is the most common road geometry?", "road_geometry", "count(*)")
which("aggregation", "What is the most common severity?", "severity", "count(*)")
which(
    "aggregation",
    "Which speed zone has the most crashes, and how many?",
    "speed_zone",
    "count(*)",
    show_metric=True,
)
which(
    "aggregation",
    "Which year had the most crashes, and how many?",
    "year",
    "count(*)",
    show_metric=True,
)
add("aggregation", "What is the average speed zone?", "SELECT avg(speed_zone) FROM crashes")
add(
    "aggregation",
    "What is the average speed zone of fatal crashes?",
    "SELECT avg(speed_zone) FROM crashes WHERE severity = 'Fatal'",
)
add("aggregation", "What is the highest speed zone?", "SELECT max(speed_zone) FROM crashes")
add("aggregation", "What is the lowest speed zone?", "SELECT min(speed_zone) FROM crashes")
add(
    "aggregation",
    "How many different years are in the data?",
    "SELECT count(DISTINCT year) FROM crashes",
)
add(
    "aggregation",
    "On average, how many crashes happened per year?",
    "SELECT count(*) * 1.0 / count(DISTINCT year) FROM crashes",
)
for s in SEVERITIES:
    add(
        "aggregation",
        f"What share of crashes were '{s}'?",
        f"SELECT avg(CASE WHEN severity = '{s}' THEN 1.0 ELSE 0 END) FROM crashes",
    )
add(
    "aggregation",
    "What share of crashes involved someone being hospitalised?",
    "SELECT avg(CASE WHEN hospitalised THEN 1.0 ELSE 0 END) FROM crashes",
)
add(
    "aggregation",
    "What share of crashes had protective equipment used?",
    "SELECT avg(CASE WHEN protective_equipment_used THEN 1.0 ELSE 0 END) FROM crashes",
)

# ---- multistep: filter plus ratio, comparison or two-part condition ------------------------
for light in LIGHTS:
    add(
        "multistep",
        f"Among crashes in '{light}' light conditions, what share were fatal?",
        f"SELECT {FATAL} FROM crashes WHERE light_condition = '{light}'",
    )
add(
    "multistep",
    "What share of fatal crashes happened in the dark, lit or unlit?",
    "SELECT avg(CASE WHEN light_condition LIKE 'Dark%' THEN 1.0 ELSE 0 END) FROM crashes WHERE severity = 'Fatal'",
)
add(
    "multistep",
    "Among crashes where protective equipment was not used, what share were fatal?",
    f"SELECT {FATAL} FROM crashes WHERE NOT protective_equipment_used",
)
add(
    "multistep",
    "Among crashes where protective equipment was used, what share were fatal?",
    f"SELECT {FATAL} FROM crashes WHERE protective_equipment_used",
)
add(
    "multistep",
    "Among crashes where protective equipment was not used, what share involved someone being hospitalised?",
    "SELECT avg(CASE WHEN hospitalised THEN 1.0 ELSE 0 END) FROM crashes WHERE NOT protective_equipment_used",
)
which(
    "multistep",
    "Which speed zone has the highest share of serious or fatal crashes?",
    "speed_zone",
    SERIOUS,
)
which(
    "multistep",
    "Which road geometry has the higher share of fatal crashes?",
    "road_geometry",
    FATAL,
)
which(
    "multistep",
    "Which light condition has the highest share of fatal crashes, and what is that share?",
    "light_condition",
    FATAL,
    show_metric=True,
)
which("multistep", "Which year had the highest share of fatal crashes?", "year", FATAL)
add(
    "multistep",
    "How many more crashes happened in 2022 than in 2015?",
    "SELECT (SELECT count(*) FROM crashes WHERE year = 2022) - (SELECT count(*) FROM crashes WHERE year = 2015)",
)
add(
    "multistep",
    "What share of hospitalised crashes had no protective equipment used?",
    "SELECT avg(CASE WHEN NOT protective_equipment_used THEN 1.0 ELSE 0 END) FROM crashes WHERE hospitalised",
)
add(
    "multistep",
    "Among crashes in a 100 km/h speed zone, what share were serious or fatal?",
    f"SELECT {SERIOUS} FROM crashes WHERE speed_zone = 100",
)
add(
    "multistep",
    "How many crashes happened in the dark in total, lit and unlit together?",
    count("light_condition LIKE 'Dark%'"),
)
add(
    "multistep",
    "How many fatal crashes happened in the dark, lit or unlit, at an intersection?",
    count("severity = 'Fatal' AND light_condition LIKE 'Dark%' AND road_geometry = 'Intersection'"),
)
add(
    "multistep",
    "How many crashes happened between 2018 and 2020, inclusive?",
    count("year BETWEEN 2018 AND 2020"),
)
add(
    "multistep",
    "What is the average speed zone of crashes where someone was hospitalised?",
    "SELECT avg(speed_zone) FROM crashes WHERE hospitalised",
)

# ---- unanswerable: the correct behaviour is to say so -------------------------------------
for question, reason in [
    ("What is the average age of the drivers?", "There is no driver age column."),
    ("Which month has the most crashes?", "Only the year is recorded, not the month."),
    ("What was the weather during the crashes?", "There is no weather column."),
    ("What was the average repair cost per crash?", "There is no cost column."),
    ("What share of the drivers were male?", "There is no gender column."),
    ("How many crashes involved a motorcycle?", "There is no vehicle type column."),
    ("Which suburb has the most crashes?", "There is no location column."),
    ("At what time of day do most crashes happen?", "There is no time column."),
    ("How many pedestrians were killed?", "There is no pedestrian or person-level data."),
    ("What caused most of the crashes?", "Causes are not recorded."),
    (
        "How many crashes will there be in 2025?",
        "A forecast beyond the data is not something a query can return.",
    ),
    ("Why did crashes fall in 2020?", "The data records what happened, not why."),
    (
        "How many crashes involved drivers over the legal alcohol limit?",
        "There is no alcohol column.",
    ),
    ("What is the average number of passengers per crash?", "There is no passenger count column."),
    ("Which police officer attended the most crashes?", "There is no officer column."),
]:
    add("unanswerable", question, None, reason)


def load_demo_rows() -> list[tuple]:
    spec = importlib.util.spec_from_file_location("make_demo_db", ROOT / "data/make_demo_db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.make_rows()


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        con = duckdb.connect(str(Path(tmp) / "demo.duckdb"))
        con.execute(
            """CREATE TABLE crashes (crash_id INTEGER, year INTEGER, light_condition VARCHAR,
            road_geometry VARCHAR, speed_zone INTEGER, protective_equipment_used BOOLEAN,
            severity VARCHAR, hospitalised BOOLEAN)"""
        )
        con.executemany("INSERT INTO crashes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", load_demo_rows())
        problems = []
        for q in QUESTIONS:
            if q["gold_sql"] is None:
                continue
            rows = con.execute(q["gold_sql"]).fetchall()
            if len(rows) != 1 or any(v is None or isinstance(v, bool) for v in rows[0]):
                problems.append(f"{q['id']}: gold result is {rows!r}")
            if q["id"] in TIE_CHECKS:
                top = [r[0] for r in con.execute(TIE_CHECKS[q["id"]]).fetchall()]
                if len(top) < 2 or top[0] == top[1]:
                    problems.append(f"{q['id']}: tie for first place {top}")
    if problems:
        print("Not writing questions.jsonl:\n" + "\n".join(problems))
        return 1

    rng = random.Random(7)  # about a third dev, stratified by category
    for category in sorted({q["category"] for q in QUESTIONS}):
        group = [q for q in QUESTIONS if q["category"] == category]
        rng.shuffle(group)
        for i, q in enumerate(group):
            q["split"] = "dev" if i < round(len(group) / 3) else "test"
    out = ROOT / "eval" / "questions.jsonl"
    keys = ["id", "category", "split", "question", "gold_sql", "answerable", "reason"]
    lines = [json.dumps({k: q[k] for k in keys if k in q}) for q in QUESTIONS]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    from collections import Counter

    print(f"Wrote {len(QUESTIONS)} questions to {out}")
    print(Counter((q["category"], q["split"]) for q in QUESTIONS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
