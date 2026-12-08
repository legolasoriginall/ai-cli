
import pytest

import ai_server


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
    # Test the new LRUCache implementation
    from cache_utils import LRUCache
    cache = LRUCache[str, str](max_size=2)
    cache.set("a", "1")
    cache.set("b", "2")
    cache.get("a")  # Access 'a' to make it recently used
    cache.set("c", "3")  # This should evict 'b'
    assert list(cache._cache.keys()) == ["a", "c"]
