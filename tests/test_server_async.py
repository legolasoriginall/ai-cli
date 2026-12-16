"""Asyncio server + async generation helpers (no real model is loaded)."""

import asyncio
import os
import socket
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_client  # noqa: E402
import ai_server  # noqa: E402
from ai_engine import LocalModel  # noqa: E402


class FakeTokenizer:
    chat_template = "{{ messages }}"
    pad_token_id = 0
    pad_token = "<pad>"
    eos_token = "<eos>"

    def __call__(self, prompt: Any, return_tensors: Any = None) -> dict[str, Any]:
        return {"input_ids": [[1, 2, 3]], "attention_mask": [[1, 1, 1]]}

    def decode(self, ids: Any, skip_special_tokens: bool = True) -> str:
        return "async answer"


class FakeLM:
    def generate(self, input_ids: Any, **kwargs: Any) -> list[list[int]]:
        return [list(input_ids[0]) + [99]]


def make_model(reply: str = "async answer") -> LocalModel:
    model = LocalModel(model=FakeLM(), tokenizer=FakeTokenizer())
    model.__dict__["reply"] = reply
    model.complete = lambda messages, n, t, p: model.__dict__["reply"]  # type: ignore[assignment]
    return model


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def teardown_function() -> None:
    ai_server.MODEL = None
    ai_server.CACHE.clear()
    os.environ.pop("AI_SERVER_PORT", None)


def test_generate_async_and_batch_with_fake_model() -> None:
    async def main() -> None:
        model = make_model("hello async")
        one = await ai_server.generate_async(model, {"prompt": "hi"})
        assert one == "hello async"
        results = await ai_server.generate_batch_async(
            model, [{"prompt": "a"}, {"prompt": "b"}])
        assert [r["generated_text"] for r in results] == ["hello async"] * 2
        assert all(r["error"] is None for r in results)

    asyncio.run(main())


def test_async_server_health_generate_and_batch() -> None:
    async def main() -> None:
        port = _free_port()
        os.environ["AI_SERVER_PORT"] = str(port)
        ai_server.MODEL = make_model("async hello")
        ai_server.MODEL_ID = "fake-model"
        ai_server.STARTUP_ERROR = ""
        ai_server.CACHE.clear()
        task = asyncio.create_task(ai_server.serve_async("127.0.0.1", port))
        try:
            for _ in range(50):
                await asyncio.sleep(0.05)
                health = await ai_client.health_async(timeout=1)
                if health and health.get("status") == "ok":
                    break
            assert health is not None and health["status"] == "ok"
            assert health["async"] is True

            text = await ai_client.generate_async({"prompt": "hi", "max_new_tokens": 5})
            assert text == "async hello"

            # raw batch request through the async HTTP handler
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            payload = b'{"prompts": [{"prompt": "a"}, {"prompt": "b"}]}'
            writer.write(
                b"POST /generate/batch HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: " + str(len(payload)).encode() + b"\r\n\r\n" + payload)
            await writer.drain()
            raw = await asyncio.wait_for(reader.read(), timeout=5)
            writer.close()
            body = raw.split(b"\r\n\r\n", 1)[1]
            import json
            data = json.loads(body)
            assert [r["generated_text"] for r in data["results"]] == ["async hello"] * 2
        finally:
            ai_server._close_async_server()
            await asyncio.wait_for(task, timeout=5)

    asyncio.run(main())
