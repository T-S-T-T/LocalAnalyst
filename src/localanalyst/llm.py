"""Thin wrapper around the model runtime so tests can swap in a scripted fake."""

import ollama

MAX_TOKENS = 1024  # a tool call is short; this stops a runaway generation
TIMEOUT_SECONDS = 180
NUM_CTX = 8192  # Ollama's default window is small; two described tables need more


def chat(model: str, messages: list[dict], schema: dict, temperature: float = 0.0) -> str:
    """Send the conversation and return the model's reply text (one JSON tool call)."""
    client = ollama.Client(timeout=TIMEOUT_SECONDS)
    reply = client.chat(
        model=model,
        messages=messages,
        format=schema,
        options={"temperature": temperature, "num_predict": MAX_TOKENS, "num_ctx": NUM_CTX},
    )
    return reply.message.content
