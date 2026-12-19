"""Answerability check: before any SQL is written, the model names the column behind each concept.

Small models often answer a question the data cannot answer by quietly using a nearby column.
Here the model must commit to one real column per concept (or "none") in a constrained reply,
and the agent abstains when any concept has none. The decision is made by code, not by asking
the model whether it "can answer".
"""

import json
import re
from collections.abc import Callable

GATE_PROMPT = """You decide whether a question can be answered from a database, before any SQL is \
written.

The tables and columns are listed below, with notes on what the values mean.

Reply with two lists:
- found: each thing the question needs that a column holds, with that column written as
  table.column.
- missing: each thing the question needs that NO column holds, named in a few words. Leave this
  list empty when every needed thing has a column.

Rules:
- List kinds of things, not values: for "accidents in 2021" the needed thing is the accident
  date, not the number 2021.
- A column that is only loosely related does not hold the thing. A road classification is not a
  road's condition. A seating position is not a person's height.
- A thing stored as a code still counts: the column notes explain the codes.
- Counting rows or people needs no column of its own: use the table's id column for "accidents"
  or "people".
- Be strict. If the data does not record it, put it in missing.
- missing holds only a property of the world that is not recorded (a colour, a cost, a nationality).
  Never put a column name, a count, a total or the answer itself in missing.

Tables and columns:
"""

MAX_CONCEPTS = 8
EMPTY = {"", "none", "n/a", "na", "nothing", "null", "-"}  # padding, not a missing concept


def gate_schema(columns: list[str]) -> dict:
    """JSON schema for the reply: what is found (with a real column) and what is missing."""
    return {
        "type": "object",
        "properties": {
            "found": {
                "type": "array",
                "maxItems": MAX_CONCEPTS,
                "items": {
                    "type": "object",
                    "properties": {
                        "concept": {"type": "string"},
                        "column": {"type": "string", "enum": columns},
                    },
                    "required": ["concept", "column"],
                },
            },
            "missing": {"type": "array", "maxItems": MAX_CONCEPTS, "items": {"type": "string"}},
        },
        "required": ["found", "missing"],
    }


def names_a_column(text: str, columns: list[str]) -> bool:
    """True when a "missing" entry just mentions a column that exists, e.g. person.sex.

    A column that exists cannot be missing, so such an entry is the model's slip, not a gap in
    the data.
    """
    real = {c.lower() for c in columns} | {c.split(".", 1)[1].lower() for c in columns}
    return any(token in real for token in re.findall(r"[a-z_]+(?:\.[a-z_]+)?", text.lower()))


def check_answerable(
    question: str,
    schema_text: str,
    columns: list[str],
    chat: Callable[..., str],
    model: str,
    temperature: float = 0.0,
) -> tuple[list[str], str]:
    """Return (concepts with no column, the raw reply). An empty list means go ahead.

    A reply that cannot be read lets the question through: the check must not block answerable
    questions because of a formatting slip.
    """
    messages = [
        {"role": "system", "content": GATE_PROMPT + schema_text},
        {"role": "user", "content": question},
    ]
    text = chat(model, messages, gate_schema(columns), temperature)
    try:
        listed = json.loads(text)["missing"]
        missing = [
            str(m).strip()
            for m in listed
            if str(m).strip().lower() not in EMPTY and not names_a_column(str(m), columns)
        ]
    except (ValueError, KeyError, TypeError):
        return [], text
    return missing, text
