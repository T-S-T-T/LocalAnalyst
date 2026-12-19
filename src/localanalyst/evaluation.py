"""Scoring and statistics for the evaluation set. Importing this needs no model.

Correct means:
- answerable question: the answer text contains every value in the gold result, and the run
  ended `answered` or `unverified`;
- unanswerable question: the run ended `abstained`.

`exec_match` is a second, stricter signal: the last query the agent actually ran returned all
gold values. It does not depend on how the model worded the answer.
"""

import json
import math
import random
import re
import statistics
from collections.abc import Callable, Iterable
from decimal import Decimal
from pathlib import Path

from .agent import ask
from .db import Db
from .grounding import NUM
from .trace import Trace
from .validator import check_sql

ANSWERED = ("answered", "unverified")
WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> set[str]:
    """Lower-case whole words, with a plain plural 's' removed ("drivers" matches "driver")."""
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in WORD.findall(text.lower())}


def load_questions(path: str | Path, split: str = "all") -> list[dict]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    return rows if split == "all" else [r for r in rows if r["split"] == split]


def load_results(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def flatten(rows: Iterable[Iterable]) -> list:
    return [float(v) if isinstance(v, Decimal) else v for row in rows for v in row]


def gold_cells(db: Db, sql: str) -> list:
    """Run trusted reference SQL and return its values as a flat list."""
    return flatten(db.con.execute(sql).fetchall())


def _number_ok(gold: float, token: str) -> bool:
    value = float(token.replace(",", ""))
    places = len(token.split(".")[1]) if "." in token else 0
    return round(gold, places) == value or round(gold * 100, places) == value


def answer_matches(answer: str, gold: list) -> bool:
    """Every gold value appears in the answer (numbers also match as rounded or percentages)."""
    if not gold:
        return False
    tokens = NUM.findall(answer)
    words = _words(answer)
    for g in gold:
        if isinstance(g, bool) or g is None:
            return False
        if isinstance(g, int | float):
            if not any(_number_ok(float(g), t) for t in tokens):
                return False
        elif not _words(str(g)) <= words:
            return False
    return True


def _same(g, h) -> bool:
    if isinstance(g, int | float) and isinstance(h, int | float):
        return math.isclose(g, h, rel_tol=1e-6, abs_tol=1e-6)
    return str(g).lower() == str(h).lower()


def execution_matches(db: Db, queries: list[str], gold: list) -> bool:
    """The last query the agent ran returned every gold value somewhere in its result."""
    if not queries or not gold:
        return False
    try:
        have = flatten(db.con.execute(check_sql(queries[-1], db.catalog)).fetchall())
    except Exception:  # any failure here simply means no match
        return False
    return all(any(_same(g, h) for h in have) for g in gold)


def score_record(question: dict, result, db: Db) -> dict:
    """One result row: the question, what the agent did, and whether that was right."""
    rec = {
        "id": question["id"],
        "category": question["category"],
        "split": question["split"],
        "question": question["question"],
        "answerable": question["answerable"],
        "status": result.status,
        "answer": result.answer or result.reason,
        "sql": result.sql,
        "executed": result.executed,
        "steps": result.steps,
        "repairs": result.repairs,
        "seconds": result.seconds,
        "ungrounded": result.ungrounded,
    }
    if question["answerable"]:
        gold = gold_cells(db, question["gold_sql"])
        accepted = [gold]
        if question.get("alt_sql"):  # for example the raw code 'D' as well as its label 'Driver'
            accepted.append(gold_cells(db, question["alt_sql"]))
        rec["gold"] = gold
        rec["matched"] = any(answer_matches(result.answer, g) for g in accepted)
        rec["exec_match"] = any(execution_matches(db, result.executed, g) for g in accepted)
        rec["correct"] = rec["matched"] and result.status in ANSWERED
    else:
        rec["gold"] = None
        rec["matched"] = rec["exec_match"] = None
        rec["correct"] = result.status == "abstained"
    # A confident wrong answer is the costly failure: the user is told nothing is wrong.
    rec["silent_wrong"] = result.status == "answered" and not rec["correct"]
    return rec


def rescore(records: list[dict], questions: list[dict], db: Db) -> list[dict]:
    """Score stored results again with the current questions and scorer. No model is run."""
    from types import SimpleNamespace

    by_id = {q["id"]: q for q in questions}
    out = []
    for r in records:
        if r["id"] not in by_id:
            continue
        stored = SimpleNamespace(
            status=r["status"],
            answer=r["answer"] if r["status"] in ANSWERED else "",
            reason="" if r["status"] in ANSWERED else r["answer"],
            sql=r["sql"],
            executed=r["executed"],
            steps=r["steps"],
            repairs=r["repairs"],
            seconds=r["seconds"],
            ungrounded=r["ungrounded"],
        )
        out.append(score_record(by_id[r["id"]], stored, db))
    return out


def run_eval(
    questions: list[dict],
    db: Db,
    chat: Callable[..., str],
    label: str,
    out_path: str | Path,
    *,
    trace: Trace | None = None,
    temperature: float = 0.0,
    on_record: Callable[[dict, int, int], None] | None = None,
    gate: bool = False,
) -> list[dict]:
    """Run every question not already in `out_path`, appending one JSON line per question.

    Interrupting and re-running resumes where it stopped.
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {r["id"] for r in load_results(out)}
    todo = [q for q in questions if q["id"] not in done]
    for i, q in enumerate(todo, 1):
        result = ask(
            q["question"], db, label, chat=chat, temperature=temperature, trace=trace, gate=gate
        )
        rec = score_record(q, result, db)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        if on_record:
            on_record(rec, i, len(todo))
    wanted = {q["id"] for q in questions}
    return [r for r in load_results(out) if r["id"] in wanted]


def bootstrap_ci(flags: list[int], resamples: int = 2000, seed: int = 0) -> tuple[float, float]:
    """95% percentile bootstrap interval for the mean of 0/1 flags."""
    if not flags:
        return 0.0, 0.0
    rng = random.Random(seed)
    n = len(flags)
    means = sorted(sum(rng.choices(flags, k=n)) / n for _ in range(resamples))
    return means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def _block(rows: list[dict]) -> dict:
    flags = [int(r["correct"]) for r in rows]
    low, high = bootstrap_ci(flags)
    answerable = [r for r in rows if r["answerable"]]
    return {
        "n": len(rows),
        "accuracy": sum(flags) / len(rows),
        "ci_low": low,
        "ci_high": high,
        "silent_wrong": sum(r["silent_wrong"] for r in rows) / len(rows),
        "over_refusal": (
            sum(r["status"] == "abstained" for r in answerable) / len(answerable)
            if answerable
            else None
        ),
        "median_seconds": statistics.median(r["seconds"] for r in rows),
    }


def summarize(records: list[dict]) -> dict[str, dict]:
    """Overall numbers plus one block per category."""
    if not records:
        return {}
    out = {"all": _block(records)}
    for cat in sorted({r["category"] for r in records}):
        out[cat] = _block([r for r in records if r["category"] == cat])
    return out


def format_report(summary: dict[str, dict], title: str = "") -> str:
    head = f"{'':14}{'n':>4}  {'accuracy':>9}  {'95% CI':>13}  {'silent wrong':>12}  {'refused':>8}"
    lines = [title, head] if title else [head]
    for name, b in summary.items():
        ci = f"{b['ci_low']:.0%}-{b['ci_high']:.0%}"
        refused = "-" if b["over_refusal"] is None else f"{b['over_refusal']:.0%}"
        lines.append(
            f"{name:14}{b['n']:>4}  {b['accuracy']:>9.0%}  {ci:>13}  "
            f"{b['silent_wrong']:>12.0%}  {refused:>8}"
        )
    lines.append("silent wrong: ended 'answered' but was not correct.")
    lines.append("refused: answerable questions where the agent abstained.")
    return "\n".join(lines)


def mcnemar_exact(a: list[bool], b: list[bool]) -> tuple[int, int, float]:
    """Exact two-sided McNemar test on paired outcomes. Returns (a_only, b_only, p)."""
    a_only = sum(x and not y for x, y in zip(a, b, strict=True))
    b_only = sum(y and not x for x, y in zip(a, b, strict=True))
    n = a_only + b_only
    if n == 0:
        return 0, 0, 1.0
    k = min(a_only, b_only)
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)
    return a_only, b_only, p


def compare(a: list[dict], b: list[dict]) -> dict:
    """Paired comparison of two result files on the questions both contain."""
    bi = {r["id"]: r for r in b}
    pairs = [(r, bi[r["id"]]) for r in a if r["id"] in bi]
    ca = [bool(x["correct"]) for x, _ in pairs]
    cb = [bool(y["correct"]) for _, y in pairs]
    a_only, b_only, p = mcnemar_exact(ca, cb)
    n = len(pairs)
    return {
        "n": n,
        "a_accuracy": sum(ca) / n if n else 0.0,
        "b_accuracy": sum(cb) / n if n else 0.0,
        "a_only": a_only,
        "b_only": b_only,
        "p": p,
    }
