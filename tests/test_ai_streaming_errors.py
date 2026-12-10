"""Pin async-server error paths and embeddings edge cases found by probing.

These cover behaviors the happy-path suite in test_ai_streaming.py does
not: model-not-ready on the async handlers, mid-stream generation
failure surfaced as an NDJSON error line, async embeddings validation,
and the explicit decision that empty strings are valid embedding texts.
"""

import asyncio
import os
import socket
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_client
import ai_server
from ai_engine import LocalModel
from errors import ErrorCode


class FakeLM:
    def generate(self, input_ids, **kwargs):
        return [list(input_ids[0]) + [99]]


def make_model(reply="hello", fail=False):
    model = LocalModel(model=FakeLM(), tokenizer=None)
    if fail:
        def boom(messages, n, t, p):
            raise RuntimeError("boom generation failed")
        model.complete = boom  # type: ignore[assignment]
    else:
        model.complete = lambda messages, n, t, p: reply  # type: ignore[assignment]
    return model


class FakeEmbedModel:
    def embeddings(self, texts):
        return [[float(len(t)), 1.0, 2.0] for t in texts]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _start_sync(model):
    port = _free_port()
    ai_server.MODEL = model
    ai_server.MODEL_ID = "fake-model"
    ai_server.STARTUP_ERROR = ""
    ai_server.CACHE.clear()
    ai_server._rate_limit_buckets.clear()
    server = ai_server.ThreadingHTTPServer(("127.0.0.1", port), ai_server.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}"


def teardown_function():
    ai_server.MODEL = None
    ai_server.CACHE.clear()
    ai_server._rate_limit_buckets.clear()
    os.environ.pop("AI_SERVER_PORT", None)


def test_sync_stream_mid_generation_error_line_becomes_client_error():
    server, url = _start_sync(make_model(fail=True))
    try:
        os.environ["AI_SERVER_PORT"] = url.rsplit(":", 1)[1]
        with pytest.raises(ai_client.AiCliError) as excinfo:
            list(ai_client.generate_stream({"prompt": "hi"}))
        assert "boom generation failed" in str(excinfo.value)
    finally:
        server.shutdown()


def test_sync_embeddings_empty_string_is_valid():
    server, url = _start_sync(FakeEmbedModel())
    try:
        os.environ["AI_SERVER_PORT"] = url.rsplit(":", 1)[1]
        # Explicit decision: "" is a valid text to embed (len 0 vector stub).
        assert ai_client.embeddings([""]) == [[0.0, 1.0, 2.0]]
    finally:
        server.shutdown()


def test_async_not_ready_and_validation_errors():
    async def main():
        port = _free_port()
        os.environ["AI_SERVER_PORT"] = str(port)
        ai_server.MODEL = None
        ai_server.MODEL_ID = "fake-model"
        ai_server.STARTUP_ERROR = ""
        ai_server.CACHE.clear()
        ai_server._rate_limit_buckets.clear()
        task = asyncio.create_task(ai_server.serve_async("127.0.0.1", port))
        try:
            for _ in range(50):
                await asyncio.sleep(0.05)
                if await ai_client.health_async(timeout=1):
                    break

            with pytest.raises(ai_client.AiCliError) as stream_exc:
                async for _ in ai_client.generate_stream_async({"prompt": "hi"}):
                    pass
            assert stream_exc.value.code == ErrorCode.MODEL_NOT_READY

            with pytest.raises(ai_client.AiCliError) as emb_exc:
                await ai_client.embeddings_async(["x"])
            assert emb_exc.value.code == ErrorCode.MODEL_NOT_READY

            ai_server.MODEL = FakeEmbedModel()
            with pytest.raises(ai_client.AiCliError) as val_exc:
                await ai_client.embeddings_async(["ok", 3])  # type: ignore[arg-type]
            assert val_exc.value.code == ErrorCode.BAD_REQUEST
        finally:
            ai_server._close_async_server()
            await asyncio.wait_for(task, timeout=5)

    asyncio.run(main())


def test_async_stream_mid_generation_error_line():
    async def main():
        port = _free_port()
        os.environ["AI_SERVER_PORT"] = str(port)
        ai_server.MODEL = make_model(fail=True)
        ai_server.MODEL_ID = "fake-model"
        ai_server.STARTUP_ERROR = ""
        ai_server.CACHE.clear()
        ai_server._rate_limit_buckets.clear()
        task = asyncio.create_task(ai_server.serve_async("127.0.0.1", port))
        try:
            for _ in range(50):
                await asyncio.sleep(0.05)
                health = await ai_client.health_async(timeout=1)
                if health and health.get("status") == "ok":
                    break
            with pytest.raises(ai_client.AiCliError) as excinfo:
                async for _ in ai_client.generate_stream_async({"prompt": "hi"}):
                    pass
            assert "boom generation failed" in str(excinfo.value)
        finally:
            ai_server._close_async_server()
            await asyncio.wait_for(task, timeout=5)

    asyncio.run(main())
