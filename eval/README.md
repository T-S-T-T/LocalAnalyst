# Evaluation

`questions.jsonl` holds 79 questions for the demo database (`data/make_demo_db.py`). Rebuild it
with `python eval/build_questions.py`, which also checks that every reference query runs and
that no "which one" question has a tie.

| Category | n | What it tests |
| --- | --- | --- |
| lookup | 23 | one filter, one count |
| aggregation | 22 | group, rank, average, share |
| multistep | 19 | a filter plus a ratio, comparison or two-part condition |
| unanswerable | 15 | the right behaviour is to say it cannot be answered |

Stats questions are not here yet because the agent has no stats tool. Add them with the tool.

About a third of each category is `dev`. Tune prompts on `dev` only. Run `test` once at the end,
for the numbers you report, and do not change the prompt afterwards.

## Run it

```powershell
localanalyst evaluate --split dev --limit 5      # quick check first
localanalyst evaluate --split dev                # all dev questions, about 10 minutes on a 3B model
localanalyst report eval\results\qwen2.5_3b-dev.jsonl
localanalyst compare eval\results\qwen2.5_3b-dev.jsonl eval\results\qwen2.5_7b-dev.jsonl
```

`evaluate` writes one line per question and skips questions already in the file, so you can
stop it and run it again. Use `--model qwen2.5:7b` (Ollama) to run another model.

## How a run is scored

- **Answerable question:** correct when the answer text contains every value that the reference
  SQL returns, and the run ended `answered` or `unverified`. A number matches if it equals the
  value rounded to the digits shown, or as a percentage of a fraction.
- **Unanswerable question:** correct when the run ended `abstained`.
- **silent wrong:** the run ended `answered` but was not correct. This is the worst failure,
  because nothing warns the user.
- **refused:** answerable questions where the agent abstained anyway.
- Each result line also has `exec_match`: whether the last query the agent ran returned the gold
  values. It ignores how the answer was worded.
- The 95% interval is a percentile bootstrap. With n = 30 per run, expect about plus or minus
  15 points, so small gaps between runs are noise. `compare` runs an exact McNemar test on the
  questions both runs answered.

## Question format

One JSON object per line: `id`, `category`, `split`, `question`, `gold_sql` (null if
unanswerable), `answerable`, and `reason` for unanswerable ones. Gold values are computed from
`gold_sql` when a run is scored, not stored.

`questions.example.jsonl` is the earlier four-question sample.

## Victorian road crash data

`questions_vic.jsonl` holds 102 questions for the real two-table database (`accident` and
`person`, joined on `accident_no`) built by `data/fetch_vic_crashes.py`. Rebuild the file with
`python eval/build_questions_vic.py --db data/vic.duckdb`; it checks every reference query
against your copy of the data. 40 questions are dev and 62 are test. Nine of the dev questions are extra
unanswerable ones, added so the answerability check could be tuned on more than five.

| Category | n | Examples |
| --- | --- | --- |
| lookup | 27 | accidents in a year, fatal accidents in a year, people of one road user type |
| aggregation | 23 | most common type, busiest day, shares, averages |
| multistep | 28 | conditions plus ratios, comparisons, and joins between the two tables |
| unanswerable | 24 | weather, suburb, vehicle make, alcohol, cost, a forecast |

```powershell
localanalyst evaluate --dataset vic --split dev --limit 5
localanalyst evaluate --dataset vic --split dev
localanalyst evaluate --dataset vic --split test      # once, with the code frozen
```

Results go to `eval/results/<model>-vic-<split>.jsonl`, so they do not overwrite the demo runs.

Most columns hold numeric codes (severity 1 to 4, light condition 1 to 9), so the model depends on
`data/dictionary_vic.yaml`, which spells out each code from the publisher's data dictionary.
Questions that need a label (for example "most common light condition") are scored on the label,
and string matching compares whole words.

Data: Victoria road crash data, Department of Transport and Planning, Victoria, licensed
CC BY 4.0 (https://opendata.transport.vic.gov.au/dataset/victoria-road-crash-data).

## Answerability check (`--gate`)

`--gate` adds a step before any SQL: the model lists each concept in the question and names the
real column that holds it, or "none". The reply is constrained to real column names, and the agent
abstains when any concept has none (`src/localanalyst/gate.py`). It is off by default so you can
measure it:

```powershell
localanalyst evaluate --dataset vic --split dev                 # baseline (resumes; runs new questions only)
localanalyst evaluate --dataset vic --split dev --gate          # writes ...-vic-gate-dev.jsonl
localanalyst compare eval\results\qwen2.5_3b-vic-dev.jsonl eval\results\qwen2.5_3b-vic-gate-dev.jsonl
```

Read the `refused` column too: a gate that abstains on answerable questions is not an improvement.
