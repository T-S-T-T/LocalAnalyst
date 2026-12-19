"""llama-cpp-python backend: runs a local GGUF file with JSON-schema constrained output.

llama-cpp-python is imported lazily, so the rest of the project (and the tests) work without it.
"""

from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

MAX_TOKENS = 1024


@lru_cache(maxsize=2)
def _load(model_path: str, n_ctx: int, n_gpu_layers: int, n_threads: int | None, chat_format):
    try:
        from llama_cpp import Llama
    except ImportError:
        raise SystemExit(
            "llama-cpp-python is not installed. See the README section "
            "'Run a model from Python (no Ollama)'."
        ) from None
    return Llama(
        model_path=model_path,
        n_ctx=n_ctx,
        n_gpu_layers=n_gpu_layers,
        n_threads=n_threads,
        chat_format=chat_format,
        verbose=False,
    )


def make_chat(
    model_path: str | Path,
    *,
    n_ctx: int = 8192,
    n_gpu_layers: int = 0,
    n_threads: int | None = None,
    chat_format: str | None = None,
    no_think: bool | None = None,
) -> Callable[..., str]:
    """Return a chat function with the same signature as llm.chat, bound to one GGUF file.

    no_think puts "/no_think" at the start of the system prompt, which switches off the extended
    thinking mode of SmolLM3. By default it is on only when the file name contains "smollm3".
    """
    path = Path(model_path)
    if not path.exists():
        raise SystemExit(f"Model file not found: {path}. Run: python scripts/download_model.py")
    if no_think is None:
        no_think = "smollm3" in path.name.lower()

    def chat(model: str, messages: list[dict], schema: dict, temperature: float = 0.0) -> str:
        llm = _load(str(path), n_ctx, n_gpu_layers, n_threads, chat_format)
        msgs = [dict(m) for m in messages]
        if no_think and msgs and msgs[0]["role"] == "system":
            msgs[0]["content"] = "/no_think\n" + msgs[0]["content"]
        out = llm.create_chat_completion(
            messages=msgs,
            response_format={"type": "json_object", "schema": schema},
            temperature=temperature,
            max_tokens=MAX_TOKENS,
        )
        return out["choices"][0]["message"]["content"]

    return chat
