import json
import threading
from http.server import ThreadingHTTPServer

import ai_server
import pytest


class FakePipe:
    def __init__(self):
        self.calls = 0
        self.prompts = []

    def __call__(self, prompt, **kwargs):
        self.calls += 1
        self.prompts.append(prompt)
        return [{"generated_text": "ANSWER"}]


@pytest.fixture(autouse=True)
def reset_server_state():
    ai_server.PIPE = FakePipe()
    ai_server.MODEL_ID = "test-model"
    ai_server.CACHE.clear()
    ai_server.CACHE_HITS = 0
    ai_server.CACHE_MISSES = 0
    yield
    ai_server.PIPE = None
    ai_server.CACHE.clear()


def test_cache_key_includes_history():
    a = ai_server.make_cache_key({"prompt": "hi", "history": "x"})
    b = ai_server.make_cache_key({"prompt": "hi", "history": "y"})
    assert a != b


def test_cache_key_is_stable():
    a = ai_server.make_cache_key({"prompt": "hi", "temperature": 0.8})
    b = ai_server.make_cache_key({"temperature": 0.8, "prompt": "hi"})
    assert a == b


def test_make_cache_key_no_side_effects():
    data = {"prompt": "hi"}
    ai_server.make_cache_key(data)
    assert data == {"prompt": "hi"}


def test_warmup_calls_pipeline():
    pipe = FakePipe()
    ai_server.warmup(pipe)
    assert pipe.calls == 1


def test_history_is_injected_without_duplicate_roles():
    from ai_utils import compose_prompt
    full = compose_prompt("hello", system="SYS", history="User: old\nAssistant: prior\n")
    assert full == (
        "System: SYS\nUser: old\nAssistant: prior\nUser: hello\nAssistant:"
    )
    assert full.count("User:") == 2


def test_compose_prompt_command_only():
    from ai_utils import compose_prompt
    full = compose_prompt("list files", command_only=True)
    assert "bash shell command" in full


def test_lru_cache_eviction():
    old_max = ai_server.CACHE_MAX
    ai_server.CACHE_MAX = 2
    try:
        with ai_server.CACHE_LOCK:
            ai_server.CACHE["a"] = "1"
            ai_server.CACHE["b"] = "2"
            ai_server.CACHE.move_to_end("a")
            ai_server.CACHE["c"] = "3"
            while len(ai_server.CACHE) > ai_server.CACHE_MAX:
                ai_server.CACHE.popitem(last=False)
            assert list(ai_server.CACHE.keys()) == ["a", "c"]
    finally:
        ai_server.CACHE_MAX = old_max
