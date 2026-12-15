"""Token streaming + embeddings endpoints and JSON tool calls.

Uses fake models only (no torch/transformers): a LocalModel with
tokenizer=None takes generate_reply's complete() path, which reports
the full text as one streamed chunk — enough to pin the NDJSON
protocol end-to-end (server <-> client) including cache behavior.
"""

import asyncio
import json
import os
import socket
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_client  # noqa: E402
import ai_engine  # noqa: E402
import ai_server  # noqa: E402
import code_agent  # noqa: E402
from ai_engine import LocalModel  # noqa: E402
from errors import AiCliError, ErrorCode  # noqa: E402


class FakeLM:
    def generate(self, input_ids: Any, **kwargs: Any) -> list[list[int]]:
        return [list(input_ids[0]) + [99]]


def make_stream_model(reply: str = "hello streaming world") -> LocalModel:
    model = LocalModel(model=FakeLM(), tokenizer=None)
    model.complete = lambda messages, n, t, p: reply  # type: ignore[assignment]
    return model


class FakeEmbedModel:
    def embeddings(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(t)), 1.0, 2.0] for t in texts]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_sync(model: Any) -> tuple[ThreadingHTTPServer, str]:
    port = _free_port()
    ai_server.MODEL = model
    ai_server.MODEL_ID = "fake-model"
    ai_server.STARTUP_ERROR = ""
    ai_server.CACHE.clear()
    ai_server._rate_limit_buckets.clear()
    server = ThreadingHTTPServer(("127.0.0.1", port), ai_server.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}"


def teardown_function() -> None:
    ai_server.MODEL = None
    ai_server.CACHE.clear()
    ai_server._rate_limit_buckets.clear()
    os.environ.pop("AI_SERVER_PORT", None)


def _post_lines(url: str, path: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url + path, data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return [json.loads(line) for line in resp.read().decode().splitlines() if line.strip()]


# --- sync server streaming ---------------------------------------------------

def test_stream_endpoint_tokens_and_done() -> None:
    server, url = _start_sync(make_stream_model("hello streaming world"))
    try:
        lines = _post_lines(url, "/generate/stream", {"prompt": "hi"})
        assert lines[0] == {"token": "hello streaming world"}
        assert lines[-1]["done"] is True
        assert lines[-1]["cached"] is False
        assert lines[-1]["model"] == "fake-model"
    finally:
        server.shutdown()


def test_stream_endpoint_second_call_is_cached() -> None:
    server, url = _start_sync(make_stream_model("hello streaming world"))
    try:
        _post_lines(url, "/generate/stream", {"prompt": "hi"})
        lines = _post_lines(url, "/generate/stream", {"prompt": "hi"})
        assert lines[0] == {"token": "hello streaming world"}
        assert lines[-1]["cached"] is True
    finally:
        server.shutdown()


def test_stream_command_only_yields_extracted_command() -> None:
    server, url = _start_sync(make_stream_model("```bash\nls -l /tmp\n```"))
    try:
        lines = _post_lines(url, "/generate/stream",
                            {"prompt": "list tmp", "command_only": True})
        assert lines[0] == {"token": "ls -l /tmp"}
        assert lines[-1]["done"] is True
    finally:
        server.shutdown()


def test_client_generate_stream_joins_tokens() -> None:
    server, url = _start_sync(make_stream_model("hello streaming world"))
    try:
        os.environ["AI_SERVER_PORT"] = url.rsplit(":", 1)[1]
        joined = "".join(ai_client.generate_stream({"prompt": "hi"}))
        assert joined == "hello streaming world"
    finally:
        server.shutdown()


def test_client_generate_stream_model_not_ready_raises_structured() -> None:
    server, url = _start_sync(None)
    ai_server.MODEL = None
    try:
        os.environ["AI_SERVER_PORT"] = url.rsplit(":", 1)[1]
        with pytest.raises(AiCliError) as excinfo:
            list(ai_client.generate_stream({"prompt": "hi"}))
        assert excinfo.value.code == ErrorCode.MODEL_NOT_READY
    finally:
        server.shutdown()


# --- embeddings ---------------------------------------------------------------

def test_embeddings_endpoint_and_client() -> None:
    server, url = _start_sync(FakeEmbedModel())
    try:
        os.environ["AI_SERVER_PORT"] = url.rsplit(":", 1)[1]
        vectors = ai_client.embeddings(["abc", "de"])
        assert vectors == [[3.0, 1.0, 2.0], [2.0, 1.0, 2.0]]
    finally:
        server.shutdown()


def test_embeddings_validation_errors() -> None:
    server, url = _start_sync(FakeEmbedModel())
    try:
        payloads: list[dict[str, Any]] = [{"texts": []}, {"texts": ["ok", 3]}, {"texts": ["x"] * 257}]
        for payload in payloads:
            body = json.dumps(payload).encode()
            req = urllib.request.Request(url + "/embeddings", data=body,
                                         headers={"Content-Type": "application/json"}, method="POST")
            with pytest.raises(urllib.error.HTTPError) as excinfo:
                urllib.request.urlopen(req, timeout=10)
            assert excinfo.value.code == 400
            assert json.loads(excinfo.value.read())["code"] == "bad_request"
    finally:
        server.shutdown()


def test_embed_texts_uses_encode_method_and_rejects_plain_objects() -> None:
    class EncModel:
        def encode(self, texts: list[str]) -> list[tuple[int, int]]:
            return [(1, 2), (3, 4)]

    assert ai_engine.embed_texts(EncModel(), ["a", "bb"]) == [[1.0, 2.0], [3.0, 4.0]]
    with pytest.raises(RuntimeError, match="does not support embeddings"):
        ai_engine.embed_texts(object(), ["x"])


# --- async server parity -------------------------------------------------------

def test_async_server_stream_and_embeddings_via_client() -> None:
    async def main() -> None:
        port = _free_port()
        os.environ["AI_SERVER_PORT"] = str(port)
        ai_server.MODEL = make_stream_model("async hello world")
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
            tokens = [t async for t in ai_client.generate_stream_async({"prompt": "hi"})]
            assert "".join(tokens) == "async hello world"

            ai_server.MODEL = FakeEmbedModel()  # type: ignore[assignment]
            vectors = await ai_client.embeddings_async(["abcd"])
            assert vectors == [[4.0, 1.0, 2.0]]
        finally:
            ai_server._close_async_server()
            await asyncio.wait_for(task, timeout=5)

    asyncio.run(main())


# --- code_agent JSON tool calls ----------------------------------------------

def test_parse_json_read_and_bash_blocks() -> None:
    prose, calls = code_agent.parse_tool_calls(
        'look:\n```json\n{"tool": "read", "path": "a.py"}\n```\n'
        'then:\n```json\n{"tool": "bash", "command": "ls -la"}\n```\n')
    assert calls == [code_agent.ToolCall("read", "a.py"),
                     code_agent.ToolCall("bash", "ls -la")]
    assert "look" in prose and "then" in prose


def test_parse_json_write_edit_grep_bodies() -> None:
    _, calls = code_agent.parse_tool_calls(
        '```json\n{"tool": "write", "path": "x.py", "content": "print(1)"}\n```\n'
        '```json\n{"tool": "edit", "path": "x.py", "old": "foo", "new": "bar"}\n```\n'
        '```json\n{"tool": "grep", "pattern": "TODO", "path": "src"}\n```\n')
    assert calls[0].body == "x.py\n---\nprint(1)"
    assert calls[1].body == "x.py\n---\nfoo\n---\nbar"
    assert calls[2].body == "TODO\n---\nsrc"


def test_parse_json_nested_args() -> None:
    _, calls = code_agent.parse_tool_calls(
        '```json\n{"tool": "bash", "args": {"command": "pwd"}}\n```')
    assert calls == [code_agent.ToolCall("bash", "pwd")]


def test_parse_json_unknown_or_malformed_stays_prose() -> None:
    prose, calls = code_agent.parse_tool_calls(
        '```json\n{"tool": "no_such_tool", "path": "a.py"}\n```\n'
        '```json\n{not json\n```\n')
    assert calls == []
    assert "no_such_tool" in prose


def test_parse_legacy_fence_still_works() -> None:
    _, calls = code_agent.parse_tool_calls("```read\na.py\n```")
    assert calls == [code_agent.ToolCall("read", "a.py")]


def test_json_write_executes(tmp_path: Path) -> None:
    state = code_agent.State(model="m", provider="local", cwd=tmp_path)
    _, calls = code_agent.parse_tool_calls(
        '```json\n{"tool": "write", "path": "hello.py", "content": "print(\'hi\')"}\n```')
    out = code_agent.execute(state, calls[0])
    assert not out.startswith("error:")
    assert (tmp_path / "hello.py").read_text(encoding="utf-8") == "print('hi')"
