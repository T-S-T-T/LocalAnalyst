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

## Run a model from Python (no Ollama)

The default model is **SmolLM3-3B** (Apache 2.0) at 4-bit, a 1.9 GB file. It downloads into
`models\`, which git ignores, and runs through `llama-cpp-python`.

```powershell
# 1. Python packages (the "models" extra adds huggingface_hub for the download)
pip install -e ".[dev,models]"

# 2. The model runtime: a prebuilt CPU wheel, so no compiler is needed.
#    --only-binary makes pip fail fast instead of starting a long compile.
pip install llama-cpp-python --only-binary=:all: --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu

# 3. Download the model into .\models (about 1.9 GB, resumable)
python scripts\download_model.py

# 4. Ask a question (uses models\HuggingFaceTB_SmolLM3-3B-Q4_K_M.gguf automatically)
localanalyst ask "How many crashes happened in 2019?"
```

Each run appends a trace to `traces\run.jsonl` (model output, repairs, tool results).

Other models: `python scripts\download_model.py --repo OWNER/REPO --file NAME.gguf`, then
`localanalyst ask "..." --model-path models\NAME.gguf`. Check the licence on the model page first.

**If something goes wrong**

- `No matching distribution found for llama-cpp-python`: there is no prebuilt wheel for your Python
  version. Create the virtual environment with Python 3.12 (`py -3.12 -m venv .venv`), or install
  Visual Studio Build Tools (C++ workload) and CMake and run
  `pip install llama-cpp-python` to compile it, or use Ollama (below).
- PowerShell refuses `Activate.ps1`: run `Set-ExecutionPolicy -Scope Process Bypass` first.
- Replies look confused or are not valid answers: add `--chat-format chatml`.
- Slow: it runs on the CPU by default. Set `--threads` to your physical core count. An optional GPU
  route is the Vulkan wheel (`.../whl/vulkan` instead of `.../whl/cpu`) with `--gpu-layers 99`;
  that route is untested here.

## Or use Ollama

```powershell
ollama pull qwen2.5:3b          # or another 3B to 4B model with tool support
localanalyst ask "How many crashes happened in 2019?" --model qwen2.5:3b
```

Ollama is used whenever no `.gguf` file is found in `models\` and `--model-path` is not given.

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
| llama-cpp-python backend and model download script | Built; tested with a fake `llama_cpp`; the tool-call schema converts cleanly with llama-cpp-python's own grammar converter |
| Run against a real local model | Next: your first job (needs the model download) |
| Phase 2: 120-question eval set, scoring and run scripts | Format in `eval/`; harness not written |
| `stat_test` and `make_chart` tools | Not started |
| Experiments (model size, quantization, ablations) | Not started |

## Known limits

- The grounding check compares numbers only. A number repeated from injected text inside a
  result would pass it, which is why the agent has no tool that changes anything.
- Column checking is approximate: it does not resolve which table a column belongs to.
- Ollama may reject the generated JSON schema (it uses `oneOf` and `$defs`). See
  `docs/adr/0001-runtime-and-constrained-output.md` for the fallback.

## Evaluate

```powershell
localanalyst evaluate --split dev --limit 5
localanalyst evaluate --split dev
localanalyst report eval\results\<model>-dev.jsonl
```

See `eval/README.md` for how runs are scored and compared.
