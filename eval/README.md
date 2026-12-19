# Evaluation questions

`questions.example.jsonl` shows the format. Phase 2 of the plan builds the 120-question set
(40 dev, 80 test) in `questions.jsonl`. One JSON object per line:

| Field | Meaning |
| --- | --- |
| `id` | Unique id |
| `category` | lookup, aggregation, multistep, stats or unanswerable |
| `split` | `dev` (tune prompts on these) or `test` (frozen at the end of phase 2) |
| `question` | The plain-English question |
| `gold_sql` | Reference SQL, or `null` if unanswerable |
| `answerable` | `false` means the correct behaviour is `cannot_answer` |
| `reason` | Why it cannot be answered (unanswerable questions only) |

The example questions run against the demo database from `data/make_demo_db.py`.
