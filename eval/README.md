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
