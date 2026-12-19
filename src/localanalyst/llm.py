"""Thin wrapper around the model runtime so tests can swap in a scripted fake."""

import ollama


def chat(model: str, messages: list[dict], schema: dict, temperature: float = 0.0) -> str:
    """Send the conversation and return the model's reply text (one JSON tool call)."""
    reply = ollama.chat(
        model=model,
        messages=messages,
        format=schema,
        options={"temperature": temperature},
    )
    return reply.message.content
