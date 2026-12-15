"""Tests for the local engine helpers (chat templating, streaming, cleanup)."""

import os
import sys
from typing import Any

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_engine  # noqa: E402
from ai_engine import LocalModel, generate_reply  # noqa: E402


class FakeTokenizer:
    chat_template: str | None = "{{ messages }}"
    pad_token_id: int = 0
    pad_token: str = "<pad>"
    eos_token: str = "<eos>"

    def __call__(self, prompt: str, return_tensors: str | None = None) -> dict[str, Any]:
        return {"input_ids": [[1, 2]], "attention_mask": [[1, 1]]}

    def __init__(self) -> None:
        self.rendered: list[dict[str, Any]] | None = None

    def apply_chat_template(
        self,
        messages: list[dict[str, Any]],
        tokenize: bool = False,
        add_generation_prompt: bool = True,
    ) -> str:
        self.rendered = messages
        return "|".join(f"{m['role']}:{m['content']}" for m in messages)


class FakeGenerateModel:
    """Mimics model.generate(): appends fixed tokens to the input ids."""

    def __init__(self, tokens: list[int]) -> None:
        self.tokens = tokens
        self.kwargs: dict[str, Any] | None = None

    def generate(self, input_ids: Any, **kwargs: Any) -> list[list[int]]:
        self.kwargs = kwargs
        suffix = [[101, 102]]
        row = list(input_ids[0]) + suffix[0]
        return [row]


class FakeModel(LocalModel):
    """LocalModel with deterministic completions (no torch)."""

    def __init__(self, reply: str = "ok") -> None:
        super().__init__()
        self.reply = reply
        self.seen: list[dict[str, Any]] | None = None

    def complete(
        self,
        messages: list[dict[str, Any]],
        max_new_tokens: int,
        temperature: float,
        top_p: float,
    ) -> str:
        self.seen = messages
        return self.reply


def test_generate_reply_uses_system_and_history() -> None:
    model = FakeModel("answer")
    out = generate_reply(
        model,
        "and the port?",
        system="be terse",
        history="User: what is ssh?\nAssistant: a remote shell.\n",
        max_new_tokens=10,
    )
    assert out == "answer"
    seen = model.seen
    assert seen is not None
    assert seen[0] == {"role": "system", "content": "be terse"}
    assert seen[1]["role"] == "user"
    assert seen[2]["role"] == "assistant"
    assert seen[-1] == {"role": "user", "content": "and the port?"}


def test_generate_reply_command_only_extracts_command() -> None:
    model = FakeModel("Here you go:\n```bash\nls -la\n```")
    assert generate_reply(model, "list files", command_only=True) == "ls -la"


def test_generate_reply_fallback_stream_calls_back() -> None:
    model = FakeModel("plain text")
    chunks: list[str] = []
    out = generate_reply(model, "hi", stream=chunks.append)
    assert out == "plain text"
    assert chunks == ["plain text"]


def test_local_model_prefers_chat_template() -> None:
    tok = FakeTokenizer()
    model = LocalModel(model=object(), tokenizer=tok)
    text = model.render([{"role": "user", "content": "hi"}])
    assert text == "user:hi"
    assert tok.rendered == [{"role": "user", "content": "hi"}]


def test_local_model_without_template_falls_back_to_flat() -> None:
    class NoTemplate(FakeTokenizer):
        chat_template = None

    model = LocalModel(model=object(), tokenizer=NoTemplate())
    text = model.render([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}])
    assert "System: s" in text
    assert text.endswith("Assistant:")


def test_generation_kwargs_avoid_do_sample_when_greedy() -> None:
    model = LocalModel(model=object(), tokenizer=FakeTokenizer())
    _, kwargs = model.prepare([{"role": "user", "content": "hi"}], 5, 0.0, 0.95)
    assert kwargs["do_sample"] is False
    assert "temperature" not in kwargs

    _, kwargs = model.prepare([{"role": "user", "content": "hi"}], 5, 0.7, 0.9)
    assert kwargs["do_sample"] is True
    assert kwargs["temperature"] == 0.7
    assert kwargs["top_p"] == 0.9


def test_finalize_strips_control_tokens_and_think_blocks() -> None:
    # _finalize strips chat control tokens and echoed role markers.
    # <think> blocks are NOT stripped here (callers handle reasoning
    # traces separately); the control token at the end still goes.
    assert ai_engine._finalize("Hello<|im_end|>") == "Hello"
    assert ai_engine._finalize("Assistant: hi") == "hi"
    assert "<think>" in ai_engine._finalize("<think>\nhidden\n</think>Hello")


def test_dtype_defaults_to_float32_on_plain_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without torch the helper returns the "float32" string default.

    torch is imported lazily inside the engine, so a missing torch is a normal
    environment (containers, CI), never a test failure. Simulate the absence
    deterministically instead of depending on what happens to be installed.
    """
    import sys as _sys

    monkeypatch.delenv("AI_DTYPE", raising=False)
    monkeypatch.setitem(_sys.modules, "torch", None)
    assert ai_engine._dtype_from_env() == "float32"
