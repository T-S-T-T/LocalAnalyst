"""Create a small synthetic crash dataset so the project runs before your real data is ready.

    python data/make_demo_db.py          # writes data/analyst.duckdb

The data is random but seeded, so everyone gets the same 5,000 rows. Severity depends on
lighting, road type, protective equipment and speed zone, so statistical questions have
real signal to find.
"""

import argparse
import random
from pathlib import Path

import duckdb

LIGHT = ["Daylight", "Dusk or dawn", "Dark - lit", "Dark - unlit"]
ROAD = ["Intersection", "Non-intersection"]
SPEED = [40, 50, 60, 80, 100]
SEVERITY = ["Property damage", "Minor injury", "Serious injury", "Fatal"]


def make_rows(n: int = 5000, seed: int = 42) -> list[tuple]:
    rng = random.Random(seed)
    rows = []
    for crash_id in range(1, n + 1):
        year = rng.randint(2015, 2022)
        light = rng.choices(LIGHT, weights=[60, 8, 20, 12])[0]
        road = rng.choices(ROAD, weights=[45, 55])[0]
        speed = rng.choice(SPEED)
        equipment = rng.random() < 0.8
        risk = (
            {"Daylight": 0.0, "Dusk or dawn": 0.05, "Dark - lit": 0.05, "Dark - unlit": 0.15}[light]
            + (0.05 if road == "Non-intersection" else 0.0)
            + (0.0 if equipment else 0.2)
            + (0.1 if speed >= 80 else 0.0)
        )
        u = rng.random()
        p_fatal = 0.01 + 0.15 * risk
        p_serious = p_fatal + 0.06 + 0.4 * risk
        p_minor = p_serious + 0.25
        severity = (
            SEVERITY[3]
            if u < p_fatal
            else SEVERITY[2]
            if u < p_serious
            else SEVERITY[1]
            if u < p_minor
            else SEVERITY[0]
        )
        hospitalised = severity in SEVERITY[2:] or (severity == SEVERITY[1] and rng.random() < 0.2)
        rows.append((crash_id, year, light, road, speed, equipment, severity, hospitalised))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("data/analyst.duckdb"))
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(args.out))
    con.execute("DROP TABLE IF EXISTS crashes")
    con.execute(
        """CREATE TABLE crashes (
            crash_id INTEGER, year INTEGER, light_condition VARCHAR, road_geometry VARCHAR,
            speed_zone INTEGER, protective_equipment_used BOOLEAN, severity VARCHAR,
            hospitalised BOOLEAN)"""
    )
    con.executemany("INSERT INTO crashes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", make_rows())
    n = con.execute("SELECT count(*) FROM crashes").fetchone()[0]
    con.close()
    print(f"Wrote {args.out} with {n} demo crash rows")


if __name__ == "__main__":
    main()
