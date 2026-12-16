"""GET /cache observability: exact, semantic and embedding cache stats."""

import json
import os
import socket
import sys
from typing import Any, cast
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from http.server import ThreadingHTTPServer  # noqa: E402

import ai_server  # noqa: E402


class FakeModel:
    def complete(self, messages: Any, max_new_tokens: Any, temperature: Any, top_p: Any) -> str:
        prompt = str(messages[-1].get("content", "")) if messages else ""
        return f"reply:{prompt}"

    def embeddings(self, texts: Any) -> list[list[float]]:
        return [[1.0, 0.0] if t.startswith("hello") else [0.0, 1.0] for t in texts]


def _reset() -> None:
    ai_server.CACHE.clear()
    ai_server.EMBED_CACHE.clear()
    ai_server.SEMANTIC_CACHE.clear()
    with ai_server._SEMANTIC_STATS_LOCK:
        ai_server._semantic_hits = 0
        ai_server._semantic_misses = 0
    ai_server._rate_limit_buckets.clear()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start(model: Any) -> tuple[Any, str]:
    port = _free_port()
    ai_server.MODEL = model
    ai_server.MODEL_ID = "fake-model"
    ai_server.STARTUP_ERROR = ""
    _reset()
    server = ThreadingHTTPServer(("127.0.0.1", port), ai_server.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}"


def _get(url: str, path: str) -> dict[str, Any]:
    with urllib.request.urlopen(url + path, timeout=10) as resp:
        return cast(dict[str, Any], json.loads(resp.read().decode()))


def _post(url: str, path: str, payload: Any) -> dict[str, Any]:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url + path, data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return cast(dict[str, Any], json.loads(resp.read().decode()))


def teardown_function() -> None:
    ai_server.MODEL = None
    _reset()
    ai_server.SEMANTIC_CACHE_ENABLED = False


def test_cache_stats_shape_and_defaults(monkeypatch: Any) -> None:
    monkeypatch.setattr(ai_server, "SEMANTIC_CACHE_ENABLED", False)
    server, url = _start(FakeModel())
    try:
        stats = _get(url, "/cache")
        assert stats["semantic"] == {"enabled": False, "hits": 0, "misses": 0, "size": 0}
        assert set(stats["embeddings"]) == {"size", "max", "hits", "misses"}
        assert "size" in stats and "hits" in stats and "misses" in stats
    finally:
        server.shutdown()


def test_cache_stats_count_semantic_hit_and_miss(monkeypatch: Any) -> None:
    monkeypatch.setattr(ai_server, "SEMANTIC_CACHE_ENABLED", True)
    server, url = _start(FakeModel())
    try:
        _post(url, "/generate", {"prompt": "hello world"})
        second = _post(url, "/generate", {"prompt": "hello there"})
        assert second["semantic"] is True
        stats = _get(url, "/cache")
        assert stats["semantic"] == {"enabled": True, "hits": 1, "misses": 1, "size": 1}
    finally:
        server.shutdown()


def test_cache_stats_disabled_semantic_not_counted(monkeypatch: Any) -> None:
    monkeypatch.setattr(ai_server, "SEMANTIC_CACHE_ENABLED", False)
    server, url = _start(FakeModel())
    try:
        _post(url, "/generate", {"prompt": "hello world"})
        _post(url, "/generate", {"prompt": "hello there"})
        stats = _get(url, "/cache")
        assert stats["semantic"]["hits"] == 0
        assert stats["semantic"]["misses"] == 0
    finally:
        server.shutdown()
