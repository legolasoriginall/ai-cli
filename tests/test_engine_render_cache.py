"""LocalModel.render cache: identical messages skip the chat template."""

import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai_engine import LocalModel  # noqa: E402


class CountingTokenizer:
    chat_template: str = "{{ messages }}"
    pad_token_id: int = 0
    pad_token: str = "<pad>"
    eos_token: str = "<eos>"

    def __init__(self) -> None:
        self.apply_calls = 0

    def apply_chat_template(
        self,
        messages: list[dict[str, Any]],
        tokenize: bool = False,
        add_generation_prompt: bool = True,
    ) -> str:
        self.apply_calls += 1
        return "|".join(f"{m['role']}:{m['content']}" for m in messages)


class FakeModelObject:
    generation_config: None = None


def _model() -> tuple[LocalModel, CountingTokenizer]:
    tokenizer = CountingTokenizer()
    return LocalModel(model=FakeModelObject(), tokenizer=tokenizer), tokenizer


def test_same_messages_rendered_twice_calls_template_once() -> None:
    model, tokenizer = _model()
    messages = [{"role": "user", "content": "hi"}]
    first = model.render(messages)
    second = model.render([dict(messages[0])])
    assert first == second == "user:hi"
    assert tokenizer.apply_calls == 1


def test_different_messages_rerender() -> None:
    model, tokenizer = _model()
    model.render([{"role": "user", "content": "one"}])
    out = model.render([{"role": "user", "content": "two"}])
    assert out == "user:two"
    assert tokenizer.apply_calls == 2


def test_render_cache_is_bounded() -> None:
    model, tokenizer = _model()
    first_messages = [{"role": "user", "content": "msg-0"}]
    for i in range(40):
        out = model.render([{"role": "user", "content": f"msg-{i}"}])
        assert out == f"user:msg-{i}"
    assert tokenizer.apply_calls == 40
    assert len(model._render_cache) <= 32
    # The oldest entry was evicted, so re-rendering it recomputes.
    assert model.render(first_messages) == "user:msg-0"
    assert tokenizer.apply_calls == 41
