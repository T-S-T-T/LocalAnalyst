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
| Results | Demo data and real Victorian data; see "Results" and "Results on real data" below |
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
  instead of abstaining. The optional `--gate` check fixes most of this but makes the agent
  refuse many answerable questions too. See "Results on real data".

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

## Results on real data

The Victorian road crash data (203,100 accidents and 474,221 people in two tables, joined on
`accident_no`; most columns are numeric codes explained by `data/dictionary_vic.yaml`). 102
questions: 40 dev and 62 test. Tuning used dev only. The test split was run once per
configuration, after the code was committed. Model: qwen2.5:3b through Ollama, temperature 0.

| Test split (62 questions) | Plain agent | With `--gate` |
| --- | --- | --- |
| Accuracy (95% bootstrap CI) | 45% (32-58%) | 44% (32-56%) |
| Lookup (18) | 72% | 39% |
| Aggregation (15) | 60% | 53% |
| Multistep (19) | 26% | 16% |
| Unanswerable (10) | 10% | 90% |
| Answerable questions answered correctly (of 52) | 27 | 18 |
| Answerable questions refused (of 52) | 3 | 18 |
| Wrong answers given (silent wrong, of 62) | 25 (40%) | 13 (21%) |

The two configurations are not distinguishable on accuracy (exact McNemar, 10 questions only the
plain agent got right, 9 only the gated agent, p = 1.0). They differ in what kind of mistake they
make: the plain agent answers questions the data cannot answer and gets joins wrong, so it gives
about twice as many wrong answers. The gated agent refuses a third of the questions it could
have answered.

The `--gate` is therefore a trade, not an improvement. Use it when a wrong answer costs more than
no answer. It stays off by default.

The dev result did not replicate. On the 40 dev questions the gate looked like a clear win (32%
to 50%, p = 0.039). I rewrote its prompt three times against those questions, so that result was
fitted to them, and the test split shows it. This is why the test split was held out.

Other findings:

- **Unanswerable questions are the main failure of the plain agent.** It substituted a nearby
  column: cost became `SUM(vehicles) * 2`, occupation became road user type, exact age became
  an age group, and a question about 2030 returned 0.
- **Joins are the second.** The 3B model often counted accidents when asked for people (for
  example, pedestrians killed), and put person-level conditions on the accident table.
- **The model confuses codes.** Both models used `day_of_week = 1` for Sunday, although the
  `day_week_desc` text column is the reliable one in this data.
- **The gate's own errors.** Asked to list what the data lacks, the 3B model sometimes lists
  columns that exist, restates the question as "missing", or matches a loosely related column
  (nationality to `licence_state`, hospital to `taken_hospital`). Code now ignores entries that
  name a real column, but the other two remain.
- **Speed.** About 15 to 25 s per question for the plain agent. With the gate, many questions
  took 70 to 90 s. I did not find out why; the gate's reply may run to the token limit.

Limits of these numbers:

- Only the 3B model was run on the test split. The 7B model was run on an earlier 31-question
  dev set only, where it scored higher than the 3B (55% against 35%, p = 0.07).
- The questions were written by the author and checked against the data.
- The unanswerable row has only 10 questions, so its percentages are very coarse.
- The scorer compares signs; I did not check whether that changes any of the vic scores.

Reproduce:

```powershell
localanalyst evaluate --dataset vic --split test
localanalyst evaluate --dataset vic --split test --gate
localanalyst compare eval\results\qwen2.5_3b-vic-test.jsonl eval\results\qwen2.5_3b-vic-gate-test.jsonl
```
