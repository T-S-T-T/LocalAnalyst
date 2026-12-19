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
- `OSError: [WinError -1073741795] ... 0xc000001d` when the model loads: the prebuilt wheel uses
  CPU instructions your processor lacks (seen on an Intel i7-8750H, which has AVX2 but no
  AVX-512). Compile it for your own CPU, or use Ollama (below), which picks the right build at
  run time.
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
| Run against a real local model | Done with Ollama (qwen2.5:3b and 7b). SmolLM3 through llama-cpp-python is untested: the prebuilt wheel crashed on the test CPU |
| Phase 2: eval set, scoring and run scripts | Done for the demo data: 79 questions (26 dev, 53 test), `evaluate`, `report`, `compare`. The planned 120 questions and the stats questions are not written |
| Results | See "Results" below |
| `stat_test` and `make_chart` tools | Not started |
| Experiments (model size, quantization, ablations) | Not started |

## Known limits

- The grounding check compares numbers only. A number repeated from injected text inside a
  result would pass it, which is why the agent has no tool that changes anything.
- Column checking is approximate: it does not resolve which table a column belongs to.
- The generated JSON schema (`oneOf` and `$defs`) was accepted by Ollama with qwen2.5. Other
  models or runtimes may reject it; see `docs/adr/0001-runtime-and-constrained-output.md`.
- The agent does not notice when a model repeats the same failing query.
- When a question asks about something with no column, a model may answer from a nearby column
  instead of abstaining. See Results.

## Real data: Victorian road crashes

```powershell
python data\fetch_vic_crashes.py                 # downloads about 65 MB, builds data\vic.duckdb
python data\profile_db.py --db data\vic.duckdb   # columns, nulls and the values they take
localanalyst tables --db data\vic.duckdb --dictionary data\dictionary_vic.yaml
localanalyst ask "How many fatal accidents were there in 2019?" --db data\vic.duckdb --dictionary data\dictionary_vic.yaml
```

Data: Victoria road crash data, Department of Transport and Planning, Victoria, licensed CC BY 4.0.
The raw CSV files go in `data\raw\` and the database in `data\vic.duckdb`; git ignores both.

## Evaluate

```powershell
localanalyst evaluate --split dev --limit 5
localanalyst evaluate --split dev
localanalyst report eval\results\<model>-dev.jsonl
```

See `eval/README.md` for how runs are scored and compared.

## Results

Measured on the synthetic demo data (one table, 5,000 rows), with Ollama, temperature 0. The
79 questions were split into 26 dev and 53 test. The prompt was tuned on dev. The test split
was run once per model, after the code was frozen. Scores are as run; see the sign note below.

| Test split (53 questions) | qwen2.5:3b | qwen2.5:7b |
| --- | --- | --- |
| Accuracy (95% bootstrap CI) | 83% (74-92%) | 81% (70-91%) |
| Lookup (15) | 15 correct | 15 correct |
| Aggregation (15) | 15 correct | 15 correct |
| Multistep (13) | 9 correct | 7 correct |
| Unanswerable (10) | 5 correct | 6 correct |
| Ended `answered` but wrong ("silent wrong") | 13% | 13% |
| Typical time per question | about 8 s | about 25 s |

The two models are not distinguishable on this set (exact McNemar test, p = 1.0), and the 3B
model is about three times faster.

What failed:

- **Unanswerable questions are the weak point.** Both models answered "weather", "time of day"
  and "what caused most crashes" from the `light_condition` column, and answered "how many
  pedestrians were killed" with the count of fatal crashes. The numbers were real query results,
  so the grounding check could not catch it.
- **Multistep shares.** Typical errors: putting both conditions inside one `AVG(CASE ...)`, so
  the denominator is every row (1.08% instead of 5.5%); filtering to the numerator's condition
  (100%); or returning a breakdown by group when asked for one total.
- **Grounding check.** It did what it is for: it flagged answers whose numbers were invented or
  worked out in the model's head as `unverified`. It does not check that the query answers the
  question asked.

Limits of these numbers:

- The data is synthetic and has a single table. The questions were written by the author and
  checked only against the data.
- With 53 questions, the interval is roughly plus or minus 10 points. Small gaps are noise.
- Dev scores are optimistic. One prompt rule, about not guessing for questions about the future,
  echoes a dev question, and the share rule matches the style of the reference SQL.
- Scoring bug found after the test run: `mult-13` ("how many more crashes in 2022 than 2015")
  has the gold value -31. Both models correctly said "31 more in 2015 than in 2022", but the scorer
  compares signs and the grounding check flagged the 31. With a sign-tolerant match the test
  scores would be 85% (3B) and 83% (7B). The scores above are as run.
- A model that sends the same failing query several times wastes its repairs and ends
  `gave_up`. The agent does not detect repeated calls.
- SmolLM3 was not evaluated: the prebuilt llama-cpp-python wheel crashed on the test machine's
  CPU (see Troubleshooting).

Reproduce:

```powershell
localanalyst evaluate --split test
localanalyst evaluate --split test --model qwen2.5:7b
localanalyst compare eval\results\qwen2.5_3b-test.jsonl eval\results\qwen2.5_7b-test.jsonl
```

Per-question results and earlier dev runs are in `eval/results/`.
