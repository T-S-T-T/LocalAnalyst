"""Grounding check: every number in an answer must appear in a tool result or the question."""

import re

NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def _values(text: str) -> list[float]:
    return [float(m.replace(",", "")) for m in NUM.findall(text)]


def ungrounded_numbers(answer: str, observations: list[str], question: str = "") -> list[str]:
    """Numbers in the answer that appear in no tool result (or in the question).

    A number also counts as grounded when it equals a result value times 100 (a percentage).
    Expect some false positives (for example a count the model worked out itself).
    """
    seen = [v for text in [*observations, question] for v in _values(text)]
    bad = []
    for token in NUM.findall(answer):
        value = float(token.replace(",", ""))
        places = len(token.split(".")[1]) if "." in token else 0
        if not any(round(v, places) == value or round(v * 100, places) == value for v in seen):
            bad.append(token)
    return bad
