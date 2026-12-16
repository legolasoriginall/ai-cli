"""Tests for the distributed coordinator local-backend fallback."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, cast
from unittest.mock import patch

import pytest

from distributed_ai.coordinator import InferenceCoordinator
from distributed_ai.inference import InferenceRequest, InferenceResponse
from distributed_ai.network import P2PNetwork
from distributed_ai.sharding import ModelRegistry
from distributed_ai.web_ui import WebUI


class FakeNetwork:
    node_id = "node-test"

    def __init__(self) -> None:
        self.handlers: dict[str, Callable[..., Any]] = {}

    def on(self, event: str, handler: Callable[..., Any]) -> None:
        self.handlers[event] = handler

    async def send(self, node_id: str, msg_type: str, payload: dict[str, Any]) -> None:
        return None


def _request(model_id: str = "free-auto", prompt: str = "hello") -> InferenceRequest:
    return InferenceRequest(
        request_id="req-1",
        model_id=model_id,
        prompt=prompt,
        params={"system": "be helpful", "history": "", "max_tokens": 32},
        requester_id="tester",
        timestamp=0.0,
    )


def _coordinator() -> InferenceCoordinator:
    return InferenceCoordinator(
        cast(P2PNetwork, FakeNetwork()), ModelRegistry(), "node-test"
    )


def test_fallback_uses_ollama_when_available() -> None:
    coord = _coordinator()

    def fake_generate(
        prompt: str, model: str = "", system: str = "", history: str = "", **kwargs: Any
    ) -> str:
        return f"ollama:{model}:{prompt}:{system}"

    with patch("ollama_provider.generate", fake_generate):
        resp = asyncio.run(coord.coordinate_inference(_request()))

    assert resp.success is True
    assert resp.text.startswith("ollama:")
    assert resp.nodes_involved == ["local:ollama"]
    assert resp.model_id == "free-auto"


def test_fallback_tries_next_backend_on_error() -> None:
    coord = _coordinator()

    def bad_ollama(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("no ollama")

    def fake_lmstudio(
        prompt: str, model: str = "", system: str = "", history: str = "", **kwargs: Any
    ) -> str:
        return f"lmstudio:{model}:{prompt}"

    with patch("ollama_provider.generate", bad_ollama), \
         patch("lmstudio_provider.generate", fake_lmstudio):
        resp = asyncio.run(coord.coordinate_inference(_request()))

    assert resp.success is True
    assert resp.text.startswith("lmstudio:")
    assert resp.nodes_involved == ["local:lmstudio"]


def test_fallback_returns_error_when_no_backend() -> None:
    coord = _coordinator()

    def bad(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError("down")

    with patch("ollama_provider.generate", bad), \
         patch("lmstudio_provider.generate", bad), \
         patch("opencode_provider.generate", bad):
        resp = asyncio.run(coord.coordinate_inference(_request()))

    assert resp.success is False
    assert "No free backend available" in (resp.error or "")
    assert resp.text == ""


def test_fallback_respects_explicit_provider_prefix() -> None:
    coord = _coordinator()

    def fake_lmstudio(
        prompt: str, model: str = "", system: str = "", history: str = "", **kwargs: Any
    ) -> str:
        return f"lmstudio:{model}"

    # ollama should not be called when model explicitly asks for lmstudio
    def bad_ollama(*args: Any, **kwargs: Any) -> str:
        raise AssertionError("ollama should not be tried first for lmstudio/ prefix")

    with patch("ollama_provider.generate", bad_ollama), \
         patch("lmstudio_provider.generate", fake_lmstudio):
        resp = asyncio.run(coord.coordinate_inference(_request(model_id="lmstudio/my-model")))

    assert resp.success is True
    assert resp.text == "lmstudio:my-model"


def test_distributed_provider_against_web_ui(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end: distributed_provider.generate() -> web_ui /api/inference -> coordinator."""
    from aiohttp.test_utils import TestClient, TestServer

    import distributed_provider

    class _Net:
        node_id = "node-test"
        peers: dict[str, Any] = {}

    class _Registry:
        models: dict[str, Any] = {}

        def get_shard_locations(self, model_id: str) -> dict[int, list[str]]:
            return {}

    class _Coord:
        async def coordinate_inference(self, request: InferenceRequest) -> InferenceResponse:
            return InferenceResponse(
                request_id=request.request_id,
                model_id=request.model_id,
                text=f"echo:{request.prompt}",
                tokens_generated=2,
                latency_ms=1.0,
                nodes_involved=["local:test"],
                success=True,
                error=None,
            )

    async def _run() -> None:
        ui = WebUI(
            cast(P2PNetwork, _Net()),
            cast(InferenceCoordinator, _Coord()),
            cast(ModelRegistry, _Registry()),
            host="127.0.0.1",
            port=0,
        )
        ui._register_routes()
        server = TestServer(ui.app)
        client = TestClient(server)
        await client.start_server()
        try:
            base = str(client.make_url("/")).rstrip("/")
            monkeypatch.setenv("AI_DISTRIBUTED_URL", base)
            # Call the sync provider in a thread (it uses urllib).
            text = await asyncio.to_thread(
                distributed_provider.generate, "hello", "free-auto", "", ""
            )
            assert text == "echo:hello"
        finally:
            await client.close()

    asyncio.run(_run())
