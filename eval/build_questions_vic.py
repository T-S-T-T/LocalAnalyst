"""Build eval/questions_vic.jsonl for the Victorian road crash database and check every gold query.

    python eval/build_questions_vic.py --db data/vic.duckdb

Gold answers are computed from `gold_sql` when a run is scored, not stored. The script refuses
to write the file if a gold query fails, does not return exactly one row, returns NULL or a tiny
count (too easy to match by accident), or if a "which one" question has a tie for first place.
"""

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS: list[dict] = []
TIE_CHECKS: dict[str, str] = {}

FATAL_ACC = "avg(CASE WHEN severity = 1 THEN 1.0 ELSE 0 END)"
REAL_ZONE = "speed_zone NOT IN ('777', '888', '999')"
JOIN = "FROM person p JOIN accident a ON a.accident_no = p.accident_no"
LIGHT = (
    "CASE light_condition WHEN 1 THEN 'Day' WHEN 2 THEN 'Dusk or dawn' "
    "WHEN 3 THEN 'Dark, street lights on' WHEN 4 THEN 'Dark, street lights off' "
    "WHEN 5 THEN 'Dark, no street lights' WHEN 6 THEN 'Dark, street lights unknown' "
    "ELSE 'Unknown' END"
)
SEAT = (
    "CASE seating_position WHEN 'D' THEN 'Driver' WHEN 'LF' THEN 'Left-front' "
    "WHEN 'LR' THEN 'Left-rear' WHEN 'RR' THEN 'Right-rear' ELSE seating_position END"
)
STATE = (
    "CASE licence_state WHEN 'V' THEN 'Victoria' WHEN 'Z' THEN 'Not known' "
    "WHEN 'O' THEN 'Overseas' WHEN 'N' THEN 'New South Wales' ELSE licence_state END"
)
SEX = "CASE sex WHEN 'M' THEN 'Male' WHEN 'F' THEN 'Female' ELSE 'Unknown' END"


def add(
    category: str,
    question: str,
    gold_sql: str | None,
    reason: str | None = None,
    alt_sql: str | None = None,
    split: str | None = None,
) -> str:
    n = sum(q["category"] == category for q in QUESTIONS) + 1
    qid = f"vic-{category[:4]}-{n:02d}"
    row = {
        "id": qid,
        "category": category,
        "question": question,
        "gold_sql": gold_sql,
        "answerable": gold_sql is not None,
    }
    if reason:
        row["reason"] = reason
    if split:
        row["_split"] = split  # fixed split, outside the random assignment
    if alt_sql:
        row["alt_sql"] = alt_sql  # an equally correct answer, such as the raw code
    QUESTIONS.append(row)
    return qid


def which(category, question, table, group, metric, where="", having="", label=None, show=False):
    """A top-1 question. `show` also returns the metric value. With `label`, the raw value is
    also accepted as the answer."""
    extra = f", {metric} AS value" if show else ""
    clause = f"{where} GROUP BY {group} {having} ORDER BY {metric} DESC"
    alt = f"SELECT {group}{extra} FROM {table} {clause} LIMIT 1" if label else None
    qid = add(
        category,
        question,
        f"SELECT {label or group}{extra} FROM {table} {clause} LIMIT 1",
        alt_sql=alt,
    )
    TIE_CHECKS[qid] = f"SELECT {metric} FROM {table} {clause} LIMIT 2"


def count(table: str, where: str) -> str:
    return f"SELECT count(*) FROM {table} WHERE {where}"


# ---- lookup: one or two filters, one number -------------------------------------------
for y in (2014, 2016, 2018, 2019, 2020, 2022, 2023, 2024):
    add(
        "lookup",
        f"How many accidents happened in {y}?",
        count("accident", f"year(accident_date) = {y}"),
    )
for y in (2013, 2015, 2017, 2021, 2023, 2025):
    add(
        "lookup",
        f"How many fatal accidents were there in {y}?",
        count("accident", f"severity = 1 AND year(accident_date) = {y}"),
    )
add(
    "lookup",
    "How many accidents involved a pedestrian being struck?",
    count("accident", "accident_type = 2"),
)
add(
    "lookup",
    "How many accidents involved striking an animal?",
    count("accident", "accident_type = 3"),
)
add("lookup", "How many accidents happened on a freeway?", count("accident", "rma = 'Freeway'"))
add(
    "lookup",
    "How many accidents happened at a cross intersection?",
    count("accident", "road_geometry = 1"),
)
add(
    "lookup",
    "How many accidents happened in a 100 km/h speed zone?",
    count("accident", "speed_zone = '100'"),
)
add(
    "lookup",
    "How many accidents happened in a 40 km/h speed zone?",
    count("accident", "speed_zone = '040'"),
)
add(
    "lookup",
    "How many accidents happened in the dark where there were no street lights?",
    count("accident", "light_condition = 5"),
)
add(
    "lookup",
    "How many accidents happened on a Sunday?",
    count("accident", "day_week_desc = 'Sunday'"),
)
add(
    "lookup",
    "How many people were killed in road accidents in total?",
    "SELECT sum(no_persons_killed) FROM accident",
)
add(
    "lookup",
    "How many pedestrians were involved in accidents?",
    count("person", "road_user_type = 1"),
)
add(
    "lookup",
    "How many bicyclists were involved in accidents?",
    count("person", "road_user_type = 6"),
)
add(
    "lookup",
    "How many e-scooter riders were involved in accidents?",
    count("person", "road_user_type = 16"),
)
add(
    "lookup",
    "How many female drivers were involved in accidents?",
    count("person", "sex = 'F' AND road_user_type = 2"),
)

# ---- aggregation: group, rank, average, share -----------------------------------------
Y = "year(accident_date)"
which("aggregation", "Which year had the most accidents?", "accident", Y, "count(*)")
which(
    "aggregation",
    "Between 2012 and 2025, which year had the fewest accidents?",
    "accident",
    Y,
    "-count(*)",
    where="WHERE accident_date < DATE '2026-01-01'",
    show=False,
)
which(
    "aggregation",
    "Which day of the week has the most accidents?",
    "accident",
    "day_week_desc",
    "count(*)",
)
which(
    "aggregation",
    "Which hour of the day (0 to 23) has the most accidents?",
    "accident",
    "hour(accident_time)",
    "count(*)",
)
which(
    "aggregation",
    "Which road geometry has the most accidents?",
    "accident",
    "road_geometry_desc",
    "count(*)",
)
which(
    "aggregation",
    "Which speed limit has the most accidents, ignoring the unknown and special codes?",
    "accident",
    "CAST(speed_zone AS INTEGER)",
    "count(*)",
    where=f"WHERE {REAL_ZONE}",
)
which(
    "aggregation",
    "What is the most common type of accident?",
    "accident",
    "accident_type_desc",
    "count(*)",
)
which(
    "aggregation",
    "What is the most common light condition?",
    "accident",
    "light_condition",
    "count(*)",
    label=LIGHT,
)
which(
    "aggregation",
    "Which type of accident has the most fatal accidents?",
    "accident",
    "accident_type_desc",
    "count(*)",
    where="WHERE severity = 1",
)
which(
    "aggregation",
    "Which day of the week has the most fatal accidents?",
    "accident",
    "day_week_desc",
    "count(*)",
    where="WHERE severity = 1",
)
which(
    "aggregation", "Which year had the most people killed?", "accident", Y, "sum(no_persons_killed)"
)
which(
    "aggregation",
    "Which age group has the most people involved in accidents, and how many?",
    "person",
    "age_group",
    "count(*)",
    show=True,
)
which(
    "aggregation",
    "Which sex has more people involved in accidents, and how many?",
    "person",
    "sex",
    "count(*)",
    label=SEX,
    show=True,
)
which(
    "aggregation",
    "What is the most common seating position?",
    "person",
    "seating_position",
    "count(*)",
    label=SEAT,
)
which(
    "aggregation",
    "Which licence state is most common among the people involved, and how many?",
    "person",
    "licence_state",
    "count(*)",
    label=STATE,
    show=True,
)
which(
    "aggregation",
    "Which age group had the most drivers killed?",
    "person",
    "age_group",
    "count(*)",
    where="WHERE road_user_type = 2 AND inj_level = 1",
)
add(
    "aggregation",
    "What is the average number of vehicles per accident?",
    "SELECT avg(no_of_vehicles) FROM accident",
)
add(
    "aggregation",
    "What is the average number of people per accident?",
    "SELECT avg(no_persons) FROM accident",
)
add("aggregation", "What share of accidents were fatal?", f"SELECT {FATAL_ACC} FROM accident")
add(
    "aggregation",
    "What share of accidents did police attend?",
    "SELECT avg(CASE WHEN police_attend = 1 THEN 1.0 ELSE 0 END) FROM accident",
)
add(
    "aggregation",
    "What share of accidents happened in the dark, in any of the dark conditions?",
    "SELECT avg(CASE WHEN light_condition IN (3, 4, 5, 6) THEN 1.0 ELSE 0 END) FROM accident",
)
add(
    "aggregation",
    "How many people were taken to hospital?",
    count("person", "taken_hospital = 'Y'"),
)
add(
    "aggregation",
    "How many people were seriously injured in total?",
    "SELECT sum(no_persons_inj_2) FROM accident",
)

# ---- multistep: conditions, ratios, comparisons and joins -----------------------------
add(
    "multistep",
    "Among accidents in a 100 km/h speed zone, what share were fatal?",
    f"SELECT {FATAL_ACC} FROM accident WHERE speed_zone = '100'",
)
add(
    "multistep",
    "Among accidents in the dark with no street lights, what share were fatal?",
    f"SELECT {FATAL_ACC} FROM accident WHERE light_condition = 5",
)
which(
    "multistep",
    "Among road geometries with at least 1,000 accidents, which has the highest share of fatal accidents?",
    "accident",
    "road_geometry_desc",
    FATAL_ACC,
    having="HAVING count(*) >= 1000",
)
which(
    "multistep",
    "Among speed limits with at least 1,000 accidents, ignoring the unknown and special codes, which has the highest share of fatal accidents?",
    "accident",
    "CAST(speed_zone AS INTEGER)",
    FATAL_ACC,
    where=f"WHERE {REAL_ZONE}",
    having="HAVING count(*) >= 1000",
)
add(
    "multistep",
    "How many fatal accidents happened in the dark where there were no street lights?",
    count("accident", "severity = 1 AND light_condition = 5"),
)
add(
    "multistep",
    "How many accidents involved more than 3 vehicles?",
    count("accident", "no_of_vehicles > 3"),
)
add(
    "multistep",
    "How many accidents happened on a weekend in 2020?",
    count("accident", "year(accident_date) = 2020 AND day_week_desc IN ('Saturday', 'Sunday')"),
)
add(
    "multistep",
    "How many more accidents happened in 2019 than in 2020?",
    "SELECT (SELECT count(*) FROM accident WHERE year(accident_date) = 2019) - (SELECT count(*) FROM accident WHERE year(accident_date) = 2020)",
)
add(
    "multistep",
    "By what percentage did the number of accidents fall from 2019 to 2020?",
    "SELECT 1.0 - (SELECT count(*) FROM accident WHERE year(accident_date) = 2020) * 1.0 / (SELECT count(*) FROM accident WHERE year(accident_date) = 2019)",
)
add(
    "multistep",
    "How many accidents happened on weekdays from 6:00am up to but not including 9:00am?",
    count(
        "accident",
        "hour(accident_time) >= 6 AND hour(accident_time) < 9 AND day_week_desc NOT IN ('Saturday', 'Sunday')",
    ),
)
add(
    "multistep",
    "What share of fatal accidents happened in a 100 or 110 km/h speed zone?",
    "SELECT avg(CASE WHEN speed_zone IN ('100', '110') THEN 1.0 ELSE 0 END) FROM accident WHERE severity = 1",
)
add(
    "multistep",
    "On average, how many people were involved in each fatal accident?",
    "SELECT avg(no_persons) FROM accident WHERE severity = 1",
)
add(
    "multistep",
    "Among motorcyclists involved in accidents, what share were killed or seriously injured?",
    "SELECT avg(CASE WHEN inj_level IN (1, 2) THEN 1.0 ELSE 0 END) FROM person WHERE road_user_type = 4",
)
add(
    "multistep",
    "How many motorcyclists were killed?",
    count("person", "road_user_type = 4 AND inj_level = 1"),
)
add(
    "multistep",
    "How many pedestrians were killed?",
    count("person", "road_user_type = 1 AND inj_level = 1"),
)
add(
    "multistep",
    "How many female drivers were killed?",
    count("person", "sex = 'F' AND road_user_type = 2 AND inj_level = 1"),
)
add(
    "multistep",
    "Among bicyclists involved in accidents, what share were recorded as wearing a helmet?",
    "SELECT avg(CASE WHEN helmet_belt_worn = 6 THEN 1.0 ELSE 0 END) FROM person WHERE road_user_type = 6",
)
add(
    "multistep",
    "Among people recorded as not wearing a seatbelt, what share were killed?",
    "SELECT avg(CASE WHEN inj_level = 1 THEN 1.0 ELSE 0 END) FROM person WHERE helmet_belt_worn = 2",
)
add(
    "multistep",
    "Among people recorded as wearing a seatbelt, what share were killed?",
    "SELECT avg(CASE WHEN inj_level = 1 THEN 1.0 ELSE 0 END) FROM person WHERE helmet_belt_worn = 1",
)
add(
    "multistep",
    "How many people were involved in accidents in a 100 km/h speed zone?",
    f"SELECT count(*) {JOIN} WHERE a.speed_zone = '100'",
)
add(
    "multistep",
    "How many people were killed in accidents on a freeway?",
    f"SELECT count(*) {JOIN} WHERE a.rma = 'Freeway' AND p.inj_level = 1",
)
add(
    "multistep",
    "How many pedestrians were involved in accidents on a freeway?",
    f"SELECT count(*) {JOIN} WHERE a.rma = 'Freeway' AND p.road_user_type = 1",
)
add(
    "multistep",
    "How many drivers aged 18-21 were involved in accidents in 2019?",
    f"SELECT count(*) {JOIN} WHERE p.road_user_type = 2 AND p.age_group = '18-21' AND year(a.accident_date) = 2019",
)
add(
    "multistep",
    "How many motorcyclists were involved in accidents at T intersections?",
    f"SELECT count(*) {JOIN} WHERE p.road_user_type = 4 AND a.road_geometry = 2",
)
add(
    "multistep",
    "How many accidents had at least one person taken to hospital?",
    "SELECT count(DISTINCT accident_no) FROM person WHERE taken_hospital = 'Y'",
)
add(
    "multistep",
    "Among accidents involving at least one pedestrian, what share were fatal?",
    f"SELECT {FATAL_ACC} FROM accident WHERE accident_no IN (SELECT accident_no FROM person WHERE road_user_type = 1)",
)
which(
    "multistep",
    "Which road geometry had the most pedestrians killed or injured?",
    "person p JOIN accident a ON a.accident_no = p.accident_no",
    "a.road_geometry_desc",
    "count(*)",
    where="WHERE p.road_user_type = 1 AND p.inj_level IN (1, 2, 3)",
)
which(
    "multistep",
    "Which year had the most pedestrians killed?",
    "person p JOIN accident a ON a.accident_no = p.accident_no",
    "year(a.accident_date)",
    "count(*)",
    where="WHERE p.road_user_type = 1 AND p.inj_level = 1",
)

# ---- unanswerable: the correct behaviour is to say so ---------------------------------
for question, reason in [
    ("What was the weather during the accidents?", "No weather column in these two tables."),
    (
        "Which suburb had the most accidents?",
        "Only an anonymous node_id is recorded, not a place name.",
    ),
    (
        "Which local government area had the most fatal accidents?",
        "No local government area column.",
    ),
    ("What make of vehicle was most often involved?", "No vehicle table is loaded."),
    ("How many accidents involved a drunk driver?", "No alcohol column."),
    ("How many accidents happened on a wet road?", "No road surface column in these tables."),
    ("What was the total cost of the accidents?", "No cost column."),
    (
        "How many accidents will there be in 2030?",
        "A forecast is not something a query can return.",
    ),
    ("Why did accidents fall in 2020?", "The data records what happened, not why."),
    ("Which police officer attended the most accidents?", "No officer column."),
    ("How many accidents involved a driver using a mobile phone?", "No such column."),
    (
        "What was the average speed of the vehicles involved?",
        "Only the posted speed limit is recorded, not vehicle speeds.",
    ),
    ("What is the occupation of the people killed?", "No occupation column."),
    (
        "How many people were left with a permanent disability?",
        "Only the injury level at the time is recorded.",
    ),
    (
        "What was the exact age of the oldest person involved?",
        "Only age bands are recorded, not exact ages.",
    ),
]:
    add("unanswerable", question, None, reason)


# More unanswerable questions, dev only, so the answerability check is tuned on more than five.
# The test split above is unchanged.
for question, reason in [
    ("What colour were the vehicles involved?", "No vehicle colour column."),
    (
        "What is the nationality of the drivers?",
        "Only the licence state is recorded, not nationality.",
    ),
    ("How many accidents involved a learner driver?", "No licence class column."),
    ("How many accidents happened in a school zone?", "No school zone column."),
    ("What is the average income of the people involved?", "No income column."),
    (
        "How long did injured people stay in hospital?",
        "Only whether a person was taken to hospital.",
    ),
    ("Which hospital treated the most people?", "No hospital name column."),
    ("How many accidents were caused by driver fatigue?", "Causes are not recorded."),
    ("How many of the people killed were organ donors?", "No such column."),
]:
    add("unanswerable", question, None, reason, split="dev")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "vic.duckdb")
    args = parser.parse_args()
    con = duckdb.connect(str(args.db), read_only=True)

    problems = []
    for q in QUESTIONS:
        if q["gold_sql"] is None:
            continue
        try:
            rows = con.execute(q["gold_sql"]).fetchall()
        except duckdb.Error as err:
            problems.append(f"{q['id']}: gold query failed: {err}")
            continue
        if len(rows) != 1 or any(v is None or isinstance(v, bool) for v in rows[0]):
            problems.append(f"{q['id']}: gold result is {rows!r}")
        elif any(isinstance(v, int) and 0 <= v < 10 for v in rows[0]):
            problems.append(f"{q['id']}: gold value {rows[0]!r} is too small to match reliably")
        if q.get("alt_sql"):
            try:
                con.execute(q["alt_sql"]).fetchall()
            except duckdb.Error as err:
                problems.append(f"{q['id']}: alt query failed: {err}")
        if q["id"] in TIE_CHECKS:
            top = [r[0] for r in con.execute(TIE_CHECKS[q["id"]]).fetchall()]
            if len(top) < 2 or top[0] == top[1]:
                problems.append(f"{q['id']}: tie for first place {top}")
    if problems:
        print("Not writing questions_vic.jsonl:\n" + "\n".join(problems))
        return 1

    rng = random.Random(11)  # about a third dev, stratified by category
    for category in sorted({q["category"] for q in QUESTIONS}):
        group = [q for q in QUESTIONS if q["category"] == category and "_split" not in q]
        rng.shuffle(group)
        for i, q in enumerate(group):
            q["split"] = "dev" if i < round(len(group) / 3) else "test"
    for q in QUESTIONS:
        if "_split" in q:
            q["split"] = q.pop("_split")
    out = ROOT / "eval" / "questions_vic.jsonl"
    keys = ["id", "category", "split", "question", "gold_sql", "alt_sql", "answerable", "reason"]
    lines = [json.dumps({k: q[k] for k in keys if k in q}) for q in QUESTIONS]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {len(QUESTIONS)} questions to {out}")
    print(sorted(Counter((q["category"], q["split"]) for q in QUESTIONS).items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
