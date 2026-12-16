"""Server optimizations: coalescing, embedding cache, semantic cache.

Fake models only: ``complete``/``embeddings`` counters pin exactly how
often the model was called. Slow generations use ``Event.wait`` so
concurrent requests reliably overlap.
"""

import asyncio
import concurrent.futures
import json
import os
import socket
import sys
from typing import Any, cast
import threading
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from http.server import ThreadingHTTPServer  # noqa: E402

import ai_server  # noqa: E402

_VECTORS = {"a": [1.0, 0.0], "b": [0.0, 1.0], "c": [1.0, 1.0]}


def _vector_for(text: Any) -> list[float]:
    if text in _VECTORS:
        return list(_VECTORS[text])
    if text.startswith("hello"):
        return [1.0, 0.0]
    return [0.0, 1.0]


class FakeModel:
    def __init__(self, delay: Any = 0.0, fail: Any = False, embed_raises: Any = False) -> None:
        self.delay = delay
        self.fail = fail
        self.embed_raises = embed_raises
        self.complete_prompts: list[str] = []
        self.encode_calls: list[list[str]] = []
        self._lock = threading.Lock()

    def complete(self, messages: Any, max_new_tokens: Any, temperature: Any, top_p: Any) -> str:
        prompt = str(messages[-1].get("content", "")) if messages else ""
        with self._lock:
            self.complete_prompts.append(prompt)
        if self.delay:
            threading.Event().wait(self.delay)
        if self.fail:
            raise RuntimeError("boom")
        return f"reply:{prompt}"

    def embeddings(self, texts: Any) -> list[list[float]]:
        with self._lock:
            self.encode_calls.append(list(texts))
        if self.embed_raises:
            raise RuntimeError("embed boom")
        return [_vector_for(text) for text in texts]


def _reset_caches() -> None:
    ai_server.CACHE.clear()
    ai_server.EMBED_CACHE.clear()
    ai_server.SEMANTIC_CACHE.clear()
    with ai_server._INFLIGHT_LOCK:
        ai_server._INFLIGHT.clear()
    ai_server._rate_limit_buckets.clear()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_sync(model: Any) -> tuple[Any, str]:
    port = _free_port()
    ai_server.MODEL = model
    ai_server.MODEL_ID = "fake-model"
    ai_server.STARTUP_ERROR = ""
    _reset_caches()
    server = ThreadingHTTPServer(("127.0.0.1", port), ai_server.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}"


def _post(url: str, path: str, payload: Any) -> dict[str, Any]:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url + path, data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return cast(dict[str, Any], json.loads(resp.read().decode()))


def teardown_function() -> None:
    ai_server.MODEL = None
    _reset_caches()
    ai_server.SEMANTIC_CACHE_ENABLED = False


# --- request coalescing -------------------------------------------------------

def test_concurrent_identical_generate_coalesces() -> None:
    model = FakeModel(delay=0.5)
    server, url = _start_sync(model)
    try:
        payload = {"prompt": "hi", "max_new_tokens": 5}
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: _post(url, "/generate", payload), range(8)))
        assert len(results) == 8
        assert {r["generated_text"] for r in results} == {"reply:hi"}
        assert model.complete_prompts == ["hi"]
        assert ai_server._INFLIGHT == {}
    finally:
        server.shutdown()


def test_coalesced_followers_reraise_leader_error() -> None:
    model = FakeModel(delay=0.4, fail=True)
    _reset_caches()

    def _run() -> Any:
        data = {"prompt": "boom prompt"}
        return ai_server._generate_via_caches(model, data, "coalesce-error-key")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_run) for _ in range(4)]
        for future in futures:
            with pytest.raises(RuntimeError):
                future.result(timeout=10)
    assert model.complete_prompts == ["boom prompt"]
    assert ai_server._INFLIGHT == {}


def test_generate_via_caches_coalesces_under_asyncio_to_thread() -> None:
    async def main() -> None:
        model = FakeModel(delay=0.4)
        _reset_caches()
        data = {"prompt": "hi"}
        results = await asyncio.gather(*[
            asyncio.to_thread(ai_server._generate_via_caches, model, data, "async-key")
            for _ in range(4)])
        assert [answer for answer, _ in results] == ["reply:hi"] * 4
        assert model.complete_prompts == ["hi"]
        assert ai_server._INFLIGHT == {}

    asyncio.run(main())


# --- per-text embeddings cache ------------------------------------------------

def test_embeddings_cache_only_encodes_misses() -> None:
    model = FakeModel()
    server, url = _start_sync(model)
    try:
        first = _post(url, "/embeddings", {"texts": ["a", "b"]})
        second = _post(url, "/embeddings", {"texts": ["b", "c"]})
        assert first["embeddings"] == [[1.0, 0.0], [0.0, 1.0]]
        assert second["embeddings"] == [[0.0, 1.0], [1.0, 1.0]]
        assert model.encode_calls == [["a", "b"], ["c"]]
    finally:
        server.shutdown()


def test_embeddings_cache_dedupes_within_one_request() -> None:
    model = FakeModel()
    server, url = _start_sync(model)
    try:
        result = _post(url, "/embeddings", {"texts": ["a", "a", "b", "a"]})
        assert result["embeddings"] == [[1.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 0.0]]
        assert model.encode_calls == [["a", "b"]]
    finally:
        server.shutdown()


# --- opt-in semantic cache -----------------------------------------------------

def test_semantic_cache_hit_params_partition_and_dissimilar_miss(monkeypatch: Any) -> None:
    monkeypatch.setattr(ai_server, "SEMANTIC_CACHE_ENABLED", True)
    model = FakeModel()
    server, url = _start_sync(model)
    try:
        first = _post(url, "/generate", {"prompt": "hello world"})
        second = _post(url, "/generate", {"prompt": "hello there"})
        assert first["generated_text"] == "reply:hello world"
        assert first["cached"] is False
        assert not first.get("semantic")
        assert second["generated_text"] == "reply:hello world"
        assert second["cached"] is True
        assert second["semantic"] is True
        assert model.complete_prompts == ["hello world"]

        # Same similar prompt but different sampling params: no semantic hit.
        other_params = _post(url, "/generate", {"prompt": "hello there", "temperature": 0.1})
        assert other_params["generated_text"] == "reply:hello there"
        assert not other_params.get("semantic")

        third = _post(url, "/generate", {"prompt": "completely different quantum question"})
        assert third["generated_text"] == "reply:completely different quantum question"
        assert not third.get("semantic")
        assert model.complete_prompts == [
            "hello world", "hello there", "completely different quantum question"]
    finally:
        server.shutdown()


def test_semantic_cache_disabled_by_default_regenerates(monkeypatch: Any) -> None:
    assert ai_server.SEMANTIC_CACHE_ENABLED is False
    monkeypatch.setattr(ai_server, "SEMANTIC_CACHE_ENABLED", False)
    model = FakeModel()
    server, url = _start_sync(model)
    try:
        first = _post(url, "/generate", {"prompt": "hello world"})
        second = _post(url, "/generate", {"prompt": "hello there"})
        assert first["generated_text"] == "reply:hello world"
        assert second["generated_text"] == "reply:hello there"
        assert second["cached"] is False
        assert not second.get("semantic")
        assert model.complete_prompts == ["hello world", "hello there"]
        assert len(ai_server.SEMANTIC_CACHE) == 0
    finally:
        server.shutdown()


def test_semantic_embedding_failure_falls_through_to_generation(monkeypatch: Any) -> None:
    monkeypatch.setattr(ai_server, "SEMANTIC_CACHE_ENABLED", True)
    model = FakeModel(embed_raises=True)
    server, url = _start_sync(model)
    try:
        first = _post(url, "/generate", {"prompt": "hello world"})
        second = _post(url, "/generate", {"prompt": "hello there"})
        assert first["generated_text"] == "reply:hello world"
        assert second["generated_text"] == "reply:hello there"
        assert not second.get("semantic")
        assert model.complete_prompts == ["hello world", "hello there"]
    finally:
        server.shutdown()


def test_cosine_similarity_zero_vector_safe() -> None:
    assert ai_server._cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0
    assert ai_server._cosine_similarity([], []) == 0.0
    assert ai_server._cosine_similarity([1.0], [1.0, 2.0]) == 0.0
    assert ai_server._cosine_similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
