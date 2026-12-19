# LocalAnalyst

A command-line agent that answers plain-English questions about your own datasets, running
offline on a small open-weight model. It calls tools (catalog, read-only SQL), shows the SQL it
used, and says "I can't answer that from this data" when it can't.

The point of the project is the engineering around a weak model: schema-constrained output, SQL
validation inside a read-only sandbox, repair, abstention, a grounding check on numbers, and a
measured evaluation.

## Quick start (Windows, PowerShell)

```powershell
cd F:\Proj\Python\LocalAnalyst
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

python data\make_demo_db.py     # synthetic crash data, so it runs before your own data is ready
localanalyst tables             # no model needed
pytest                          # no model needed
```

Install [Ollama](https://ollama.com), pull a small model, then ask a question:

```powershell
ollama pull qwen2.5:3b          # or another 3B to 4B model with tool support; check the Ollama library
localanalyst ask "How many crashes happened in 2019?" --model qwen2.5:3b
```

Each run appends a trace to `traces/run.jsonl` (model output, repairs, tool results).

### Using your own data

1. Put Parquet files in `data\parquet\` (one table per file).
2. `python data\build_db.py` builds `data\analyst.duckdb`. The agent opens it read-only.
3. Describe every table and column in `data\dictionary.yaml`. This is the cheapest accuracy gain.

## How it works

```
question -> agent loop -> local model (JSON-only output)
                              |
                       validator (schema, SQL allowlist) --rejected--> error back to the model
                              |
                       tool executor (read-only DuckDB)  --result--> history
                              |
            final_answer / cannot_answer -> grounding check -> answer + trace
```

Safety layers: constrained output, SQL validator (sqlglot), read-only DuckDB with external
access disabled and configuration locked, a repair loop (3 repairs, 8 steps, 120 s), abstention,
and a check that every number in an answer appears in a tool result. `tests/` holds ten attack
tests; none need a model.

## Status

| Piece | State |
| --- | --- |
| Phase 1: agent loop, `list_tables`, `describe_table`, `run_sql`, `final_answer`, `cannot_answer` | Built; tested with a scripted fake model |
| Run against a real local model | Next: your first job (needs Ollama) |
| Phase 2: 120-question eval set, scoring and run scripts | Format in `eval/`; harness not written |
| `stat_test` and `make_chart` tools | Not started |
| Experiments (model size, quantization, ablations) | Not started |

## Known limits

- The grounding check compares numbers only. A number repeated from injected text inside a
  result would pass it, which is why the agent has no tool that changes anything.
- Column checking is approximate: it does not resolve which table a column belongs to.
- Ollama may reject the generated JSON schema (it uses `oneOf` and `$defs`). See
  `docs/adr/0001-runtime-and-constrained-output.md` for the fallback.
