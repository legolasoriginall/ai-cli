from typing import Any, cast

import pytest

import ai_server


class FakePipe:
    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[Any] = []

    def __call__(self, prompt: Any, **kwargs: Any) -> list[Any]:
        self.calls += 1
        self.prompts.append(prompt)
        return [{"generated_text": "ANSWER"}]


@pytest.fixture(autouse=True)
def reset_server_state() -> Any:
    cast(Any, ai_server).PIPE = FakePipe()
    ai_server.MODEL_ID = "test-model"
    ai_server.CACHE.clear()
    cast(Any, ai_server).CACHE_HITS = 0
    cast(Any, ai_server).CACHE_MISSES = 0
    yield
    cast(Any, ai_server).PIPE = None
    ai_server.CACHE.clear()


def test_cache_key_includes_history() -> None:
    a = ai_server.make_cache_key({"prompt": "hi", "history": "x"})
    b = ai_server.make_cache_key({"prompt": "hi", "history": "y"})
    assert a != b


def test_cache_key_is_stable() -> None:
    a = ai_server.make_cache_key({"prompt": "hi", "temperature": 0.8})
    b = ai_server.make_cache_key({"temperature": 0.8, "prompt": "hi"})
    assert a == b


def test_make_cache_key_no_side_effects() -> None:
    data = {"prompt": "hi"}
    ai_server.make_cache_key(data)
    assert data == {"prompt": "hi"}


def test_warmup_calls_pipeline() -> None:
    pipe = FakePipe()
    ai_server.warmup(pipe)
    assert pipe.calls == 1


def test_history_is_injected_without_duplicate_roles() -> None:
    from ai_utils import compose_prompt
    full = compose_prompt("hello", system="SYS", history="User: old\nAssistant: prior\n")
    assert full == (
        "System: SYS\nUser: old\nAssistant: prior\nUser: hello\nAssistant:"
    )
    assert full.count("User:") == 2


def test_compose_prompt_command_only() -> None:
    from ai_utils import compose_prompt
    full = compose_prompt("list files", command_only=True)
    assert "bash shell command" in full


def test_lru_cache_eviction() -> None:
    from cache_utils import LRUCache
    cache: LRUCache[str, str] = LRUCache(max_size=2)
    cache.set("a", "1")
    cache.set("b", "2")
    cache.get("a")  # touch "a" to make it recently used
    cache.set("c", "3")  # should evict "b" (least recently used)
    assert cache.get("a") == "1"
    assert cache.get("c") == "3"
    assert cache.get("b") is None  # evicted
    stats = cache.stats()
    assert stats["size"] == 2
    assert stats["hits"] >= 2  # at least "a" hit + final get("a") + get("c")
    assert stats["misses"] >= 1  # "b" was missed
