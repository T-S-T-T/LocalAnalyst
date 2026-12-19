# 0001. Ollama runtime, schema-constrained output, hand-written loop

Status: accepted

## Context

The agent must run offline on a laptop with about 4 GB of VRAM using a 1.5B to 8B model at
4-bit. Small models often break free-form tool-call formats, and the project's value is in
the engineering around a weak model.

## Decision

- Run models through Ollama (llama.cpp underneath) and pass a JSON schema as the `format`
  argument, so every reply is one valid tool call.
- Build the schema at start-up from the real table names, so `describe_table` cannot name a
  table that does not exist.
- Write the agent loop by hand (no agent framework) so every limit, retry and check is visible.
- Treat the SQL validator as a first filter only. The real wall is a read-only DuckDB file
  with external access disabled and configuration locked.

## Consequences

- Format errors are close to impossible; wrong choices and wrong values still happen and are
  handled by repair, abstention and the grounding check.
- If Ollama rejects the generated schema (it uses `oneOf` and `$defs`), simplify the schema or
  switch to llama.cpp with a GBNF grammar.
