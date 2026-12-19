"""The agent loop: model proposes one tool call, we validate it, run it, and repeat."""

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from . import llm
from .db import Db
from .gate import check_answerable
from .grounding import ungrounded_numbers
from .prompts import SYSTEM_PROMPT, wrap_result
from .schemas import CALL, build_schema
from .trace import Trace
from .validator import SqlRejected, check_sql

MAX_STEPS = 8
MAX_REPAIRS = 3
MAX_SECONDS = 120
NEEDS_DESCRIBE = {"run_sql", "final_answer", "cannot_answer"}
PRELOAD_MAX_TABLES = 5  # describe every table up front when the database is this small


@dataclass
class AgentResult:
    status: str  # answered | unverified | abstained | gave_up
    answer: str = ""
    sql: list[str] = field(default_factory=list)
    reason: str = ""
    ungrounded: list[str] = field(default_factory=list)
    executed: list[str] = field(default_factory=list)  # queries that actually ran
    steps: int = 0
    repairs: int = 0
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def dispatch(call, db: Db) -> str:
    """Run one validated, non-terminal tool call."""
    match call.tool:
        case "list_tables":
            return db.list_tables()
        case "describe_table":
            return db.describe(call.table)
        case "run_sql":
            return db.run(check_sql(call.query, db.catalog))
    raise ValueError(f"Unknown tool {call.tool}")


def ask(
    question: str,
    db: Db,
    model: str,
    *,
    chat: Callable[..., str] = llm.chat,
    system_prompt: str = SYSTEM_PROMPT,
    temperature: float = 0.0,
    trace: Trace | None = None,
    max_steps: int = MAX_STEPS,
    max_repairs: int = MAX_REPAIRS,
    max_seconds: float = MAX_SECONDS,
    preload_schema: bool = True,
    gate: bool = False,
) -> AgentResult:
    trace = trace or Trace()
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": question},
    ]
    schema = build_schema(list(db.catalog))
    seen: list[str] = []  # tool results, for the grounding check
    repairs, steps, started = 0, 0, time.monotonic()
    executed: list[str] = []
    schema_text = ""
    described = False  # the model must look at a table before it may query or conclude
    trace.log(event="start", question=question, model=model, temperature=temperature)

    if preload_schema and len(db.catalog) <= PRELOAD_MAX_TABLES:
        # Small models skip the look-before-you-query step, so the agent does it for them.
        # The exchange is written as ordinary tool calls so the model sees the usual pattern.
        steps_taken = [({"tool": "list_tables"}, db.list_tables())]
        for table in db.catalog:
            steps_taken.append(({"tool": "describe_table", "table": table}, db.describe(table)))
        for tool_call, result in steps_taken:
            messages.append({"role": "assistant", "content": json.dumps(tool_call)})
            messages.append({"role": "user", "content": wrap_result(result)})
            seen.append(result)
        described = True
        trace.log(event="preload", tables=list(db.catalog))
        schema_text = "\n\n".join(seen)

    def finish(**kw) -> AgentResult:
        result = AgentResult(
            steps=steps,
            repairs=repairs,
            seconds=round(time.monotonic() - started, 2),
            executed=list(executed),
            **kw,
        )
        trace.log(event="end", **result.to_dict())
        return result

    if gate and schema_text:
        columns = [f"{t}.{c}" for t in db.catalog for c in db.columns(t)]
        try:
            missing, raw = check_answerable(
                question, schema_text, columns, chat, model, temperature
            )
        except Exception as err:  # runtime stopped, timed out or crashed
            trace.log(event="model_error", step=0, error=repr(err))
            return finish(status="gave_up", reason=f"The model call failed: {err}")
        trace.log(event="gate", missing=missing, output=raw)
        if missing:
            return finish(
                status="abstained",
                reason="The data has no column for: " + ", ".join(missing) + ".",
            )

    while steps < max_steps and time.monotonic() - started <= max_seconds:
        steps += 1
        try:
            text = chat(model, messages, schema, temperature)
        except Exception as err:  # runtime stopped, timed out or crashed
            trace.log(event="model_error", step=steps, error=repr(err))
            return finish(status="gave_up", reason=f"The model call failed: {err}")
        trace.log(event="model", step=steps, output=text)
        messages.append({"role": "assistant", "content": text})
        try:
            call = CALL.validate_python(json.loads(text))
            if call.tool in NEEDS_DESCRIBE and not described:
                raise ValueError(
                    "Call describe_table on the table first. You need its real column names "
                    "before you can write SQL, answer, or say it cannot be answered."
                )
            if call.tool == "cannot_answer":
                return finish(status="abstained", reason=call.reason)
            if call.tool == "final_answer":
                bad = ungrounded_numbers(call.answer, seen, question)
                return finish(
                    status="unverified" if bad else "answered",
                    answer=call.answer,
                    sql=call.sql_used,
                    ungrounded=bad,
                )
            result = dispatch(call, db)
            described = described or call.tool == "describe_table"
            if call.tool == "run_sql":
                executed.append(call.query)
        except (ValueError, SqlRejected) as err:  # bad JSON, bad schema, bad SQL, DB error
            repairs += 1
            trace.log(event="repair", step=steps, error=str(err))
            if repairs > max_repairs:
                break
            advice = "Fix the call and try again."
            if "Unknown column" in str(err) or "Unknown table" in str(err):
                advice += (
                    " If the data has no column for what the question asks, it cannot be"
                    " answered: reply with cannot_answer instead of guessing another column."
                )
            messages.append({"role": "user", "content": wrap_result(f"Error: {err}\n{advice}")})
            continue
        trace.log(event="tool", step=steps, tool=call.tool, result=result)
        seen.append(result)
        messages.append({"role": "user", "content": wrap_result(result)})

    return finish(status="gave_up", reason="Step, repair or time limit reached.")
