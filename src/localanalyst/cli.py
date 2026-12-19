"""Command line: `localanalyst ask "..."` and `localanalyst tables`."""

import os
from pathlib import Path

import typer

from .agent import ask as run_agent
from .db import Db
from .trace import Trace

app = typer.Typer(add_completion=False, no_args_is_help=True)

DEFAULT_DB = Path("data/analyst.duckdb")
DEFAULT_DICTIONARY = Path("data/dictionary.yaml")
DEFAULT_MODEL = os.environ.get("LOCALANALYST_MODEL", "qwen2.5:3b")


@app.command()
def tables(
    db: Path = typer.Option(DEFAULT_DB, help="DuckDB file built by data/build_db.py"),
    dictionary: Path = typer.Option(DEFAULT_DICTIONARY, help="Data dictionary YAML"),
) -> None:
    """List the tables the agent can see (no model needed)."""
    typer.echo(Db(db, dictionary).list_tables())


@app.command()
def ask(
    question: str = typer.Argument(..., help="A plain-English question about the data"),
    db: Path = typer.Option(DEFAULT_DB, help="DuckDB file built by data/build_db.py"),
    dictionary: Path = typer.Option(DEFAULT_DICTIONARY, help="Data dictionary YAML"),
    model: str = typer.Option(DEFAULT_MODEL, help="Ollama model tag (or set LOCALANALYST_MODEL)"),
    temperature: float = typer.Option(0.0, help="0 for consistent tool calls"),
    trace: Path = typer.Option(Path("traces/run.jsonl"), help="JSONL trace file"),
) -> None:
    """Ask one question and print the answer, the SQL used and how the run ended."""
    result = run_agent(
        question, Db(db, dictionary), model, temperature=temperature, trace=Trace(trace)
    )
    typer.echo(
        f"status: {result.status}  ({result.steps} steps, {result.repairs} repairs, "
        f"{result.seconds} s)"
    )
    if result.answer:
        typer.echo(f"\n{result.answer}")
    for sql in result.sql:
        typer.echo(f"\nSQL: {sql}")
    if result.ungrounded:
        typer.echo(f"\nWarning: numbers not found in any tool result: {result.ungrounded}")
    if result.reason:
        typer.echo(f"\n{result.reason}")


if __name__ == "__main__":
    app()
