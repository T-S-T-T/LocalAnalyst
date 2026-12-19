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


def build_chat(model_path, model, n_ctx, gpu_layers, threads, chat_format):
    """The chat function and a label for it: a local GGUF if there is one, else Ollama."""
    gguf = resolve_model_path(model_path)
    if gguf is None:
        return llm.chat, model
    from .llm_llamacpp import make_chat

    chat = make_chat(
        gguf, n_ctx=n_ctx, n_gpu_layers=gpu_layers, n_threads=threads, chat_format=chat_format
    )
    return chat, gguf.name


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
    gate: bool = typer.Option(
        False, "--gate/--no-gate", help="Check the data has the columns first"
    ),
    trace: Path = typer.Option(Path("traces/run.jsonl"), help="JSONL trace file"),
) -> None:
    """Ask one question and print the answer, the SQL used and how the run ended."""
    chat, label = build_chat(model_path, model, n_ctx, gpu_layers, threads, chat_format)
    typer.echo(f"model: {label}")
    result = run_agent(
        question,
        Db(db, dictionary),
        label,
        chat=chat,
        temperature=temperature,
        trace=Trace(trace),
        gate=gate,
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


DATASETS = {
    "demo": (Path("eval/questions.jsonl"), DEFAULT_DB, DEFAULT_DICTIONARY),
    "vic": (
        Path("eval/questions_vic.jsonl"),
        Path("data/vic.duckdb"),
        Path("data/dictionary_vic.yaml"),
    ),
}


@app.command()
def evaluate(
    split: str = typer.Option(
        "dev", help="dev, test or all. Tune on dev; use test once at the end."
    ),
    dataset: str = typer.Option(
        "demo", help="demo or vic: picks the questions, database and dictionary"
    ),
    questions: Path | None = typer.Option(None, help="Question file (default: from --dataset)"),
    out: Path | None = typer.Option(
        None, help="Results file (default: eval/results/<model>-<split>.jsonl)"
    ),
    limit: int | None = typer.Option(None, help="Only run the first N questions (quick check)"),
    db: Path | None = typer.Option(None, help="DuckDB file (default: from --dataset)"),
    dictionary: Path | None = typer.Option(None, help="Data dictionary (default: from --dataset)"),
    model_path: Path | None = typer.Option(None, help="GGUF file (default: models/ if present)"),
    model: str = typer.Option(DEFAULT_MODEL, help="Ollama model tag (used when no GGUF is found)"),
    n_ctx: int = typer.Option(8192),
    gpu_layers: int = typer.Option(0),
    threads: int | None = typer.Option(None),
    chat_format: str | None = typer.Option(None),
    gate: bool = typer.Option(
        False, "--gate/--no-gate", help="Check the data has the columns first"
    ),
    trace: Path = typer.Option(Path("traces/eval.jsonl"), help="JSONL trace file"),
) -> None:
    """Run the evaluation questions and score them. Safe to interrupt: re-run to resume."""
    from .evaluation import format_report, load_questions, run_eval, summarize

    if split not in ("dev", "test", "all"):
        raise typer.BadParameter("split must be dev, test or all")
    if dataset not in DATASETS:
        raise typer.BadParameter(f"dataset must be one of {', '.join(DATASETS)}")
    default_q, default_db, default_dict = DATASETS[dataset]
    questions, db, dictionary = questions or default_q, db or default_db, dictionary or default_dict
    rows = load_questions(questions, split)
    if limit:
        rows = rows[:limit]
    chat, label = build_chat(model_path, model, n_ctx, gpu_layers, threads, chat_format)
    if out is None:
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in label)
        tag = ("" if dataset == "demo" else f"{dataset}-") + ("gate-" if gate else "")
        out = Path("eval/results") / f"{safe}-{tag}{split}.jsonl"
    typer.echo(f"model: {label}  questions: {len(rows)} ({split})  results: {out}")

    def progress(rec: dict, i: int, total: int) -> None:
        mark = "ok  " if rec["correct"] else "FAIL"
        typer.echo(f"[{i}/{total}] {mark} {rec['id']} {rec['status']} {rec['seconds']}s")

    records = run_eval(
        rows,
        Db(db, dictionary),
        chat,
        label,
        out,
        trace=Trace(trace),
        on_record=progress,
        gate=gate,
    )
    typer.echo("\n" + format_report(summarize(records), f"{label} on {split}"))


@app.command()
def rescore(
    results: Path = typer.Argument(..., help="A results .jsonl file"),
    dataset: str = typer.Option("demo", help="demo or vic"),
    out: Path | None = typer.Option(
        None, help="Where to write (default: <results>.rescored.jsonl)"
    ),
) -> None:
    """Score stored results again with the current scorer and questions. No model is run."""
    import json

    from .evaluation import format_report, load_questions, load_results, summarize
    from .evaluation import rescore as rescore_records

    if dataset not in DATASETS:
        raise typer.BadParameter(f"dataset must be one of {', '.join(DATASETS)}")
    question_file, db_file, dictionary_file = DATASETS[dataset]
    old = load_results(results)
    new = rescore_records(old, load_questions(question_file), Db(db_file, dictionary_file))
    changed = [n["id"] for o, n in zip(old, new, strict=True) if o["correct"] != n["correct"]]
    out = out or results.with_suffix(".rescored.jsonl")
    out.write_text("".join(json.dumps(r, default=str) + "\n" for r in new), encoding="utf-8")
    typer.echo(f"changed: {changed or 'none'}  written to {out}")
    typer.echo(format_report(summarize(new), str(out)))


@app.command()
def report(results: Path = typer.Argument(..., help="A results .jsonl file")) -> None:
    """Print accuracy, a bootstrap 95% interval and failure counts for a results file."""
    from .evaluation import format_report, load_results, summarize

    typer.echo(format_report(summarize(load_results(results)), str(results)))


@app.command()
def compare(
    a: Path = typer.Argument(..., help="Results file A"),
    b: Path = typer.Argument(..., help="Results file B"),
) -> None:
    """Paired comparison of two runs on the same questions (exact McNemar test)."""
    from .evaluation import compare as compare_runs
    from .evaluation import load_results

    r = compare_runs(load_results(a), load_results(b))
    typer.echo(f"questions in both: {r['n']}")
    typer.echo(f"A correct {r['a_accuracy']:.0%}, B correct {r['b_accuracy']:.0%}")
    typer.echo(f"only A right: {r['a_only']}, only B right: {r['b_only']}, p = {r['p']:.3f}")
    typer.echo("p below 0.05 suggests a real difference; above that, it could be chance.")


if __name__ == "__main__":
    app()
