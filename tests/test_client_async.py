"""True-async (aiohttp) client paths: generate_stream_async / embeddings_async.

Runs against ai_server.serve_async with fake models only. The sync
ai_client.generate_stream / ai_client.embeddings are monkeypatched to
raise AssertionError in the aiohttp-path tests, proving the native
aiohttp code — not the thread bridge — served the request.
"""

import asyncio
import os
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_client
import ai_server
from ai_engine import LocalModel
from errors import ErrorCode


class FakeLM:
    def generate(self, input_ids, **kwargs):
        return [list(input_ids[0]) + [99]]


def make_stream_model(reply="hello aiohttp world"):
    model = LocalModel(model=FakeLM(), tokenizer=None)
    model.complete = lambda messages, n, t, p: reply  # type: ignore[assignment]
    return model


def make_failing_model():
    model = LocalModel(model=FakeLM(), tokenizer=None)

    def boom(messages, n, t, p):
        raise RuntimeError("boom generation failed")

    model.complete = boom  # type: ignore[assignment]
    return model


class FakeEmbedModel:
    def embeddings(self, texts):
        return [[float(len(t)), 1.0, 2.0] for t in texts]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def teardown_function():
    ai_server.MODEL = None
    ai_server.CACHE.clear()
    buckets = getattr(ai_server, "_rate_limit_buckets", None)
    if buckets is not None:
        buckets.clear()
    os.environ.pop("AI_SERVER_PORT", None)


async def _wait_listening(port: int) -> None:
    for _ in range(50):
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            await asyncio.sleep(0.05)
            continue
        writer.close()
        await writer.wait_closed()
        return


@asynccontextmanager
async def _serve(model) -> AsyncIterator[None]:
    port = _free_port()
    os.environ["AI_SERVER_PORT"] = str(port)
    ai_server.MODEL = model
    ai_server.MODEL_ID = "fake-model"
    ai_server.STARTUP_ERROR = ""
    ai_server.CACHE.clear()
    buckets = getattr(ai_server, "_rate_limit_buckets", None)
    if buckets is not None:
        buckets.clear()
    task = asyncio.create_task(ai_server.serve_async("127.0.0.1", port))
    try:
        await _wait_listening(port)
        yield
    finally:
        ai_server._close_async_server()
        await asyncio.wait_for(task, timeout=5)


def _forbidden_sync_stream(payload):
    raise AssertionError("sync generate_stream used; aiohttp path expected")


def _forbidden_sync_embeddings(texts):
    raise AssertionError("sync embeddings used; aiohttp path expected")


def test_generate_stream_async_aiohttp_joins_tokens(monkeypatch):
    monkeypatch.setattr(ai_client, "generate_stream", _forbidden_sync_stream)

    async def main():
        async with _serve(make_stream_model("hello aiohttp world")):
            tokens = [t async for t in ai_client.generate_stream_async({"prompt": "hi"})]
            assert "".join(tokens) == "hello aiohttp world"

    asyncio.run(main())


def test_embeddings_async_aiohttp_returns_vectors(monkeypatch):
    monkeypatch.setattr(ai_client, "embeddings", _forbidden_sync_embeddings)

    async def main():
        async with _serve(FakeEmbedModel()):
            vectors = await ai_client.embeddings_async(["abc", "de"])
            assert vectors == [[3.0, 1.0, 2.0], [2.0, 1.0, 2.0]]

    asyncio.run(main())


def test_generate_stream_async_model_not_ready(monkeypatch):
    monkeypatch.setattr(ai_client, "generate_stream", _forbidden_sync_stream)

    async def main():
        async with _serve(None):
            with pytest.raises(ai_client.AiCliError) as excinfo:
                async for _ in ai_client.generate_stream_async({"prompt": "hi"}):
                    pass
            assert excinfo.value.code == ErrorCode.MODEL_NOT_READY
            assert excinfo.value.http_status == 503
            assert "server error 503" in str(excinfo.value)

    asyncio.run(main())


def test_generate_stream_async_mid_stream_failure(monkeypatch):
    monkeypatch.setattr(ai_client, "generate_stream", _forbidden_sync_stream)

    async def main():
        async with _serve(make_failing_model()):
            with pytest.raises(ai_client.AiCliError) as excinfo:
                async for _ in ai_client.generate_stream_async({"prompt": "hi"}):
                    pass
            assert "boom generation failed" in str(excinfo.value)

    asyncio.run(main())


def test_async_client_falls_back_without_aiohttp(monkeypatch):
    # None in sys.modules makes `import aiohttp` raise ImportError.
    monkeypatch.setitem(sys.modules, "aiohttp", None)

    async def main():
        async with _serve(make_stream_model("via thread bridge")):
            tokens = [t async for t in ai_client.generate_stream_async({"prompt": "hi"})]
            assert "".join(tokens) == "via thread bridge"
            ai_server.MODEL = FakeEmbedModel()
            vectors = await ai_client.embeddings_async(["abcd"])
            assert vectors == [[4.0, 1.0, 2.0]]

    asyncio.run(main())
