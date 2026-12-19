"""Command line: `localanalyst ask "..."` and `localanalyst tables`."""

import os
from pathlib import Path

import typer

from . import llm
from .agent import ask as run_agent
from .db import Db
from .trace import Trace

app = typer.Typer(add_completion=False, no_args_is_help=True)

DEFAULT_DB = Path("data/analyst.duckdb")
DEFAULT_DICTIONARY = Path("data/dictionary.yaml")
DEFAULT_MODEL = os.environ.get("LOCALANALYST_MODEL", "qwen2.5:3b")
DEFAULT_GGUF = Path("models") / "HuggingFaceTB_SmolLM3-3B-Q4_K_M.gguf"


def resolve_model_path(model_path: Path | None) -> Path | None:
    """Use the given GGUF file, else the default downloaded one if it exists, else None (Ollama)."""
    if model_path is not None:
        return model_path
    env = os.environ.get("LOCALANALYST_MODEL_PATH")
    if env:
        return Path(env)
    return DEFAULT_GGUF if DEFAULT_GGUF.exists() else None


@app.command()
def tables(
    db: Path = typer.Option(DEFAULT_DB, help="DuckDB file built by data/build_db.py"),
    dictionary: Path = typer.Option(DEFAULT_DICTIONARY, help="Data dictionary YAML"),
) -> None:
    """List the tables and their columns the agent can see (no model needed)."""
    database = Db(db, dictionary)
    typer.echo(database.list_tables())
    for table in database.catalog:
        typer.echo("\n" + database.describe(table))


@app.command()
def ask(
    question: str = typer.Argument(..., help="A plain-English question about the data"),
    db: Path = typer.Option(DEFAULT_DB, help="DuckDB file built by data/build_db.py"),
    dictionary: Path = typer.Option(DEFAULT_DICTIONARY, help="Data dictionary YAML"),
    model_path: Path | None = typer.Option(
        None,
        help="GGUF file to run with llama-cpp-python. Default: the file in models/ if present, "
        "else Ollama.",
    ),
    model: str = typer.Option(DEFAULT_MODEL, help="Ollama model tag (used when no GGUF is found)"),
    n_ctx: int = typer.Option(8192, help="Context window for a GGUF model"),
    gpu_layers: int = typer.Option(0, help="Layers to offload to the GPU (0 = CPU only)"),
    threads: int | None = typer.Option(None, help="CPU threads (default: llama.cpp decides)"),
    chat_format: str | None = typer.Option(
        None, help="Override the chat template, for example chatml, if replies look confused"
    ),
    temperature: float = typer.Option(0.0, help="0 for consistent tool calls"),
    trace: Path = typer.Option(Path("traces/run.jsonl"), help="JSONL trace file"),
) -> None:
    """Ask one question and print the answer, the SQL used and how the run ended."""
    chat, label = llm.chat, model
    gguf = resolve_model_path(model_path)
    if gguf is not None:
        from .llm_llamacpp import make_chat

        chat = make_chat(
            gguf, n_ctx=n_ctx, n_gpu_layers=gpu_layers, n_threads=threads, chat_format=chat_format
        )
        label = gguf.name
    typer.echo(f"model: {label}")
    result = run_agent(
        question, Db(db, dictionary), label, chat=chat, temperature=temperature, trace=Trace(trace)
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
