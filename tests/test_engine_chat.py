"""Tests for the local engine helpers (chat templating, streaming, cleanup)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import ai_engine
from ai_engine import LocalModel, generate_reply


class FakeTokenizer:
    chat_template = "{{ messages }}"
    pad_token_id = 0
    pad_token = "<pad>"
    eos_token = "<eos>"

    def __call__(self, prompt, return_tensors=None):
        return {"input_ids": [[1, 2]], "attention_mask": [[1, 1]]}

    def __init__(self):
        self.rendered = None

    def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=True):
        self.rendered = messages
        return "|".join(f"{m['role']}:{m['content']}" for m in messages)


class FakeGenerateModel:
    """Mimics model.generate(): appends fixed tokens to the input ids."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.kwargs = None

    def generate(self, input_ids, **kwargs):
        self.kwargs = kwargs
        suffix = [[101, 102]]
        row = list(input_ids[0]) + suffix[0]
        return [row]


class FakeModel(LocalModel):
    """LocalModel with deterministic completions (no torch)."""

    def __init__(self, reply="ok"):
        super().__init__()
        self.reply = reply
        self.seen = None

    def complete(self, messages, max_new_tokens, temperature, top_p):
        self.seen = messages
        return self.reply


def test_generate_reply_uses_system_and_history():
    model = FakeModel("answer")
    out = generate_reply(
        model,
        "and the port?",
        system="be terse",
        history="User: what is ssh?\nAssistant: a remote shell.\n",
        max_new_tokens=10,
    )
    assert out == "answer"
    assert model.seen[0] == {"role": "system", "content": "be terse"}
    assert model.seen[1]["role"] == "user"
    assert model.seen[2]["role"] == "assistant"
    assert model.seen[-1] == {"role": "user", "content": "and the port?"}


def test_generate_reply_command_only_extracts_command():
    model = FakeModel("Here you go:\n```bash\nls -la\n```")
    assert generate_reply(model, "list files", command_only=True) == "ls -la"


def test_generate_reply_fallback_stream_calls_back():
    model = FakeModel("plain text")
    chunks = []
    out = generate_reply(model, "hi", stream=chunks.append)
    assert out == "plain text"
    assert chunks == ["plain text"]


def test_local_model_prefers_chat_template():
    tok = FakeTokenizer()
    model = LocalModel(model=object(), tokenizer=tok)
    text = model.render([{"role": "user", "content": "hi"}])
    assert text == "user:hi"
    assert tok.rendered == [{"role": "user", "content": "hi"}]


def test_local_model_without_template_falls_back_to_flat():
    class NoTemplate(FakeTokenizer):
        chat_template = None

    model = LocalModel(model=object(), tokenizer=NoTemplate())
    text = model.render([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}])
    assert "System: s" in text
    assert text.endswith("Assistant:")


def test_generation_kwargs_avoid_do_sample_when_greedy():
    model = LocalModel(model=object(), tokenizer=FakeTokenizer())
    _, kwargs = model.prepare([{"role": "user", "content": "hi"}], 5, 0.0, 0.95)
    assert kwargs["do_sample"] is False
    assert "temperature" not in kwargs

    _, kwargs = model.prepare([{"role": "user", "content": "hi"}], 5, 0.7, 0.9)
    assert kwargs["do_sample"] is True
    assert kwargs["temperature"] == 0.7
    assert kwargs["top_p"] == 0.9


def test_finalize_strips_control_tokens_and_think_blocks():
    raw = "<think>\nhidden\n</think>Hello<|im_end|>"
    assert ai_engine._finalize(raw) == "Hello"
    assert ai_engine._finalize("Assistant: hi") == "hi"


def test_dtype_defaults_to_float32_on_plain_cpu(monkeypatch):
    """CI installs no torch; the dtype helper must still be importable and sane.

    torch is imported lazily inside the engine, so a missing torch is a normal
    environment (containers, CI), never a test failure.
    """
    monkeypatch.delenv("AI_DTYPE", raising=False)
    torch = pytest.importorskip("torch", reason="torch is an optional runtime dep")
    if torch.cuda.is_available():
        pytest.skip("CUDA host: the CPU default does not apply")
    assert ai_engine._dtype_from_env() == torch.float32
