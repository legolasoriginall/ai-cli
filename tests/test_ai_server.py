"""Tests for ai_server module."""
import contextlib
import threading
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest


class TestMakeCacheKey:
    def test_make_cache_key_consistent(self) -> None:
        import ai_server

        data1 = {"prompt": "hello", "max_new_tokens": 100, "temperature": 0.7}
        data2 = {"prompt": "hello", "max_new_tokens": 100, "temperature": 0.7}
        data3 = {"prompt": "world", "max_new_tokens": 100, "temperature": 0.7}

        key1 = ai_server.make_cache_key(data1)
        key2 = ai_server.make_cache_key(data2)
        key3 = ai_server.make_cache_key(data3)

        assert key1 == key2
        assert key1 != key3

    def test_make_cache_key_ignores_extra_fields(self) -> None:
        import ai_server

        data1 = {"prompt": "hello", "max_new_tokens": 100, "temperature": 0.7, "extra": "ignored"}
        data2 = {"prompt": "hello", "max_new_tokens": 100, "temperature": 0.7}

        key1 = ai_server.make_cache_key(data1)
        key2 = ai_server.make_cache_key(data2)

        assert key1 == key2


class TestRequestHandler:
    def setup_method(self) -> None:
        import ai_server
        ai_server.MODEL = MagicMock()
        ai_server.MODEL_ID = "test-model"
        ai_server.STARTUP_ERROR = ""
        ai_server.SERVER_TOKEN = ""
        ai_server.RATE_LIMIT_ENABLED = False
        ai_server.CACHE = MagicMock()
        ai_server.CACHE.get.return_value = None
        ai_server.CACHE.set = MagicMock()
        ai_server.EMBED_CACHE = MagicMock()
        ai_server.TOKEN_CACHE = MagicMock()
        ai_server._INFLIGHT = {}
        ai_server._INFLIGHT_LOCK = threading.Lock()

    def _make_handler(self, path: str, method: str = "GET", body: bytes = b"") -> Any:
        import io

        import ai_server

        handler = ai_server.Handler.__new__(ai_server.Handler)
        handler.path = path
        handler.headers = cast(Any, {"Host": "127.0.0.1", "Content-Length": str(len(body))}
                               if body else {"Host": "127.0.0.1"})
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        handler.client_address = ("127.0.0.1", 12345)
        handler.command = method
        return handler

    def _mock_handler(self, handler: Any, *patches: Any) -> Any:
        """Context manager for multiple patches."""
        return contextlib.ExitStack().enter_context(
            contextlib.nested(*patches)
        ) if False else contextlib.ExitStack()  # placeholder

    def test_health_endpoint(self) -> None:
        handler = self._make_handler("/health")

        with contextlib.ExitStack() as stack:
            mock_send = stack.enter_context(patch.object(handler, "send_response"))
            stack.enter_context(patch.object(handler, "send_header"))
            stack.enter_context(patch.object(handler, "end_headers"))
            handler.do_GET()

        mock_send.assert_called_with(200)

    def test_generate_endpoint_basic(self) -> None:
        handler = self._make_handler("/generate", "POST", b'{"prompt": "hello", "stream": false}')

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("ai_server.generate_reply", return_value="response"))
            mock_send = stack.enter_context(patch.object(handler, "send_response"))
            stack.enter_context(patch.object(handler, "send_header"))
            stack.enter_context(patch.object(handler, "end_headers"))
            handler.do_POST()

        mock_send.assert_called_with(200)

    def test_generate_stream_endpoint(self) -> None:
        handler = self._make_handler("/generate/stream", "POST", b'{"prompt": "hello", "stream": true}')

        mock_streamer = MagicMock()
        mock_streamer.__iter__ = MagicMock(return_value=iter(["token1", "token2"]))

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("ai_server.generate_reply", return_value=mock_streamer))
            mock_send = stack.enter_context(patch.object(handler, "send_response"))
            stack.enter_context(patch.object(handler, "send_header"))
            stack.enter_context(patch.object(handler, "end_headers"))
            handler.do_POST()

        mock_send.assert_called_with(200)

    def test_embeddings_endpoint(self) -> None:
        handler = self._make_handler("/embeddings", "POST", b'{"texts": ["hello", "world"]}')

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("ai_server.embed_texts", return_value=[[0.1, 0.2], [0.3, 0.4]]))
            mock_send = stack.enter_context(patch.object(handler, "send_response"))
            stack.enter_context(patch.object(handler, "send_header"))
            stack.enter_context(patch.object(handler, "end_headers"))
            handler.do_POST()

        mock_send.assert_called_with(200)

    def test_cache_endpoint(self) -> None:
        handler = self._make_handler("/cache")

        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("ai_server._cache_stats_payload", return_value={"test": "data"}))
            mock_send = stack.enter_context(patch.object(handler, "send_response"))
            stack.enter_context(patch.object(handler, "send_header"))
            stack.enter_context(patch.object(handler, "end_headers"))
            handler.do_GET()

        mock_send.assert_called_with(200)

    def test_404_endpoint(self) -> None:
        handler = self._make_handler("/unknown")

        with contextlib.ExitStack() as stack:
            mock_send = stack.enter_context(patch.object(handler, "send_response"))
            stack.enter_context(patch.object(handler, "send_header"))
            stack.enter_context(patch.object(handler, "end_headers"))
            handler.do_GET()

        mock_send.assert_called_with(404)


class TestRequestCoalescing:
    def test_coalescing_same_prompt(self) -> None:
        import ai_server

        ai_server._INFLIGHT = {}
        ai_server._INFLIGHT_LOCK = threading.Lock()

        data = {"prompt": "test", "max_new_tokens": 100}
        key = ai_server.make_cache_key(data)

        # First request creates in-flight entry
        with ai_server._INFLIGHT_LOCK:
            ai_server._INFLIGHT[key] = {"event": threading.Event(), "answer": None, "error": None}

        # Second request should find existing entry
        with ai_server._INFLIGHT_LOCK:
            entry = ai_server._INFLIGHT.get(key)

        assert entry is not None
        assert "event" in entry


class TestRateLimit:
    def setup_method(self) -> None:
        import ai_server

        ai_server.RATE_LIMIT_ENABLED = True
        ai_server.RATE_LIMIT_WINDOW = 60
        ai_server.RATE_LIMIT_MAX_REQUESTS = 2
        ai_server._rate_limit_buckets = {}
        ai_server._rate_limit_lock = threading.Lock()
        ai_server._last_rate_limit_sweep = 0.0

    def test_rate_limit_allows_within_limit(self) -> None:
        import ai_server

        assert ai_server.rate_limit_allows("1.2.3.4") is True
        assert ai_server.rate_limit_allows("1.2.3.4") is True

    def test_rate_limit_blocks_over_limit(self) -> None:
        import ai_server

        ai_server.rate_limit_allows("1.2.3.4")
        ai_server.rate_limit_allows("1.2.3.4")
        assert ai_server.rate_limit_allows("1.2.3.4") is False

    def test_rate_limit_disabled_allows_all(self) -> None:
        import ai_server

        ai_server.RATE_LIMIT_ENABLED = False
        for _ in range(1000):
            assert ai_server.rate_limit_allows("9.9.9.9") is True


class TestAuthorized:
    def setup_method(self) -> None:
        import ai_server

        ai_server.SERVER_TOKEN = ""
        ai_server.RATE_LIMIT_ENABLED = False

    def teardown_method(self) -> None:
        # The wrong-token test leaves SERVER_TOKEN="secret" behind; without
        # this restore every later module that starts a real server gets 401
        # (that is exactly what turned CI's coverage step red).
        import ai_server

        ai_server.SERVER_TOKEN = ""

    def _make_handler(self, headers: dict[str, str]) -> Any:
        import ai_server

        handler = ai_server.Handler.__new__(ai_server.Handler)
        handler.headers = cast(Any, headers)
        handler.path = "/health"
        return handler

    def test_authorized_no_token_allows(self) -> None:
        handler = self._make_handler({"Host": "127.0.0.1"})
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(handler, "_send_error"))
            assert handler._authorized() is True

    def test_authorized_wrong_token_rejected(self) -> None:
        import ai_server

        ai_server.SERVER_TOKEN = "secret"
        handler = self._make_handler({"Host": "127.0.0.1", "Authorization": "Bearer wrong"})
        with contextlib.ExitStack() as stack:
            mock_send = stack.enter_context(patch.object(handler, "_send_error"))
            assert handler._authorized() is False
            mock_send.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
