"""The llama.cpp backend with a fake llama_cpp module: no model or compiler needed."""

import sys
import types

import pytest

from localanalyst import cli, llm_llamacpp
from localanalyst.schemas import build_schema


class FakeLlama:
    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls: list = []
        FakeLlama.instances.append(self)

    def create_chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        return {"choices": [{"message": {"content": '{"tool": "list_tables"}'}}]}


@pytest.fixture
def fake_llama(monkeypatch):
    FakeLlama.instances.clear()
    llm_llamacpp._load.cache_clear()
    module = types.ModuleType("llama_cpp")
    module.Llama = FakeLlama
    monkeypatch.setitem(sys.modules, "llama_cpp", module)
    yield FakeLlama
    llm_llamacpp._load.cache_clear()


def test_passes_schema_and_returns_content(fake_llama, tmp_path):
    gguf = tmp_path / "some-model.gguf"
    gguf.write_bytes(b"x")
    chat = llm_llamacpp.make_chat(gguf, n_ctx=4096, n_gpu_layers=5)
    schema = build_schema(["crashes"])
    messages = [{"role": "system", "content": "sys"}, {"role": "user", "content": "q"}]

    assert chat("ignored", messages, schema, 0.0) == '{"tool": "list_tables"}'

    llama = fake_llama.instances[0]
    assert llama.kwargs["model_path"] == str(gguf)
    assert llama.kwargs["n_ctx"] == 4096 and llama.kwargs["n_gpu_layers"] == 5
    call = llama.calls[0]
    assert call["response_format"] == {"type": "json_object", "schema": schema}
    assert call["temperature"] == 0.0
    assert call["messages"][0]["content"] == "sys"  # no /no_think for other models
    assert messages[0]["content"] == "sys"  # the caller's messages are not modified


def test_smollm3_gets_no_think_prefix(fake_llama, tmp_path):
    gguf = tmp_path / "HuggingFaceTB_SmolLM3-3B-Q4_K_M.gguf"
    gguf.write_bytes(b"x")
    chat = llm_llamacpp.make_chat(gguf)
    chat("m", [{"role": "system", "content": "sys"}], {}, 0.0)
    assert fake_llama.instances[0].calls[0]["messages"][0]["content"] == "/no_think\nsys"


def test_model_is_loaded_once(fake_llama, tmp_path):
    gguf = tmp_path / "m.gguf"
    gguf.write_bytes(b"x")
    chat = llm_llamacpp.make_chat(gguf)
    for _ in range(3):
        chat("m", [{"role": "user", "content": "q"}], {}, 0.0)
    assert len(fake_llama.instances) == 1


def test_missing_file_gives_a_clear_message(tmp_path):
    with pytest.raises(SystemExit, match="download_model.py"):
        llm_llamacpp.make_chat(tmp_path / "missing.gguf")


def test_missing_llama_cpp_gives_a_clear_message(monkeypatch, tmp_path):
    llm_llamacpp._load.cache_clear()
    monkeypatch.setitem(sys.modules, "llama_cpp", None)  # makes the import fail
    gguf = tmp_path / "m.gguf"
    gguf.write_bytes(b"x")
    chat = llm_llamacpp.make_chat(gguf)
    with pytest.raises(SystemExit, match="llama-cpp-python is not installed"):
        chat("m", [{"role": "user", "content": "q"}], {}, 0.0)
    llm_llamacpp._load.cache_clear()


def test_cli_picks_the_default_gguf_only_if_it_exists(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LOCALANALYST_MODEL_PATH", raising=False)
    assert cli.resolve_model_path(None) is None  # falls back to Ollama
    (tmp_path / "models").mkdir()
    default = tmp_path / cli.DEFAULT_GGUF
    default.write_bytes(b"x")
    assert cli.resolve_model_path(None) == cli.DEFAULT_GGUF
    other = tmp_path / "other.gguf"
    assert cli.resolve_model_path(other) == other  # an explicit path always wins
