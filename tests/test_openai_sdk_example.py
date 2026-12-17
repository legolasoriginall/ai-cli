"""Tests for examples/openai_sdk_client.py.

The example needs the optional ``openai`` SDK, so every test here skips when it
is not installed. The router itself is stubbed with ``http.server`` on an
ephemeral port, which keeps the test hermetic — no network, no real router.
"""

from __future__ import annotations

import importlib.util
import json
import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

pytest.importorskip("openai", reason="optional openai SDK not installed")

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "openai_sdk_client.py"
UPSTREAM = "stub/auto:smart"


def _load_example() -> ModuleType:
    """Import examples/openai_sdk_client.py as a throwaway module."""
    spec = importlib.util.spec_from_file_location("openai_sdk_client", EXAMPLE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _StubHandler(BaseHTTPRequestHandler):
    """Minimal OpenAI-compatible ``/v1/chat/completions`` endpoint."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args: Any) -> None:  # keep pytest output clean
        pass

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        body: dict[str, Any] = json.loads(self.rfile.read(length) or b"{}")
        model = body.get("model", "auto")
        prompt = body["messages"][-1]["content"]
        text = f"[{model}] echo: {prompt}"

        if body.get("stream"):
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("x-routed-via", UPSTREAM)
            self.send_header("Connection", "close")
            self.end_headers()
            for word in text.split(" "):
                chunk = {
                    "id": "stub-1",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": model,
                    "choices": [{"index": 0, "delta": {"content": word + " "}}],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        payload = {
            "id": "stub-1",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 7, "completion_tokens": 9, "total_tokens": 16},
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("x-routed-via", UPSTREAM)
        self.end_headers()
        self.wfile.write(data)


class _StubServer(HTTPServer):
    """HTTPServer whose handler threads never block teardown.

    ``HTTPServer`` keeps ``daemon_threads = False``, so ``server_close()`` waits
    for every still-open keep-alive connection to finish and the test hangs.
    """

    daemon_threads = True
    allow_reuse_address = True


@pytest.fixture()
def stub_router() -> Iterator[str]:
    server = _StubServer(("127.0.0.1", 0), _StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_parse_args_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FREELLMAPI_BASE_URL", raising=False)
    monkeypatch.delenv("FREELLMAPI_MODEL", raising=False)
    module = _load_example()

    args = module.parse_args([])

    assert args.base_url == module.DEFAULT_BASE_URL
    assert args.model == module.DEFAULT_MODEL
    assert args.prompt == module.DEFAULT_PROMPT
    assert args.stream is False


def test_parse_args_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FREELLMAPI_BASE_URL", "http://example.test/v1")
    monkeypatch.setenv("FREELLMAPI_MODEL", "auto:fast")
    module = _load_example()

    args = module.parse_args(["hello"])

    assert args.base_url == "http://example.test/v1"
    assert args.model == "auto:fast"
    assert args.prompt == "hello"


def test_buffered_completion_prints_reply_and_route(
    stub_router: str, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_example()

    rc = module.main(["--base-url", stub_router, "--model", "auto:smart", "ping"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "[auto:smart] echo: ping" in out
    assert f"Routed via: {UPSTREAM}" in out
    assert "prompt=7" in out and "completion=9" in out


def test_streaming_completion_prints_reply(
    stub_router: str, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load_example()

    rc = module.main(
        ["--base-url", stub_router, "--timeout", "5", "--stream", "count to five"]
    )

    assert rc == 0
    out = capsys.readouterr().out
    assert "[auto] echo: count to five" in out


def test_unreachable_router_reports_error(capsys: pytest.CaptureFixture[str]) -> None:
    module = _load_example()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]

    rc = module.main(
        ["--base-url", f"http://127.0.0.1:{free_port}/v1", "--timeout", "2", "hi"]
    )

    assert rc == 1
    assert "Request failed" in capsys.readouterr().err
