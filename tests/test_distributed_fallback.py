"""Tests for the distributed coordinator local-backend fallback."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from distributed_ai.coordinator import InferenceCoordinator
from distributed_ai.inference import InferenceRequest
from distributed_ai.sharding import ModelRegistry


class FakeNetwork:
    node_id = "node-test"

    def __init__(self):
        self.handlers = {}

    def on(self, event, handler):
        self.handlers[event] = handler

    async def send(self, node_id, msg_type, payload):
        return None


def _request(model_id="free-auto", prompt="hello"):
    return InferenceRequest(
        request_id="req-1",
        model_id=model_id,
        prompt=prompt,
        params={"system": "be helpful", "history": "", "max_tokens": 32},
        requester_id="tester",
        timestamp=0.0,
    )


def test_fallback_uses_ollama_when_available():
    net = FakeNetwork()
    coord = InferenceCoordinator(net, ModelRegistry(), "node-test")

    def fake_generate(prompt, model="", system="", history="", **kwargs):
        return f"ollama:{model}:{prompt}:{system}"

    with patch("ollama_provider.generate", fake_generate):
        resp = asyncio.run(coord.coordinate_inference(_request()))

    assert resp.success is True
    assert resp.text.startswith("ollama:")
    assert resp.nodes_involved == ["local:ollama"]
    assert resp.model_id == "free-auto"


def test_fallback_tries_next_backend_on_error():
    net = FakeNetwork()
    coord = InferenceCoordinator(net, ModelRegistry(), "node-test")

    def bad_ollama(*args, **kwargs):
        raise RuntimeError("no ollama")

    def fake_lmstudio(prompt, model="", system="", history="", **kwargs):
        return f"lmstudio:{model}:{prompt}"

    with patch("ollama_provider.generate", bad_ollama), \
         patch("lmstudio_provider.generate", fake_lmstudio):
        resp = asyncio.run(coord.coordinate_inference(_request()))

    assert resp.success is True
    assert resp.text.startswith("lmstudio:")
    assert resp.nodes_involved == ["local:lmstudio"]


def test_fallback_returns_error_when_no_backend():
    net = FakeNetwork()
    coord = InferenceCoordinator(net, ModelRegistry(), "node-test")

    def bad(*args, **kwargs):
        raise RuntimeError("down")

    with patch("ollama_provider.generate", bad), \
         patch("lmstudio_provider.generate", bad), \
         patch("opencode_provider.generate", bad):
        resp = asyncio.run(coord.coordinate_inference(_request()))

    assert resp.success is False
    assert "No free backend available" in (resp.error or "")
    assert resp.text == ""


def test_fallback_respects_explicit_provider_prefix():
    net = FakeNetwork()
    coord = InferenceCoordinator(net, ModelRegistry(), "node-test")

    def fake_lmstudio(prompt, model="", system="", history="", **kwargs):
        return f"lmstudio:{model}"

    # ollama should not be called when model explicitly asks for lmstudio
    def bad_ollama(*args, **kwargs):
        raise AssertionError("ollama should not be tried first for lmstudio/ prefix")

    with patch("ollama_provider.generate", bad_ollama), \
         patch("lmstudio_provider.generate", fake_lmstudio):
        resp = asyncio.run(coord.coordinate_inference(_request(model_id="lmstudio/my-model")))

    assert resp.success is True
    assert resp.text == "lmstudio:my-model"


def test_distributed_provider_against_web_ui(monkeypatch):
    """End-to-end: distributed_provider.generate() -> web_ui /api/inference -> coordinator."""
    from aiohttp.test_utils import TestClient, TestServer
    import distributed_provider

    class _Net:
        node_id = "node-test"
        peers = {}

    class _Registry:
        models = {}

        def get_shard_locations(self, model_id):
            return {}

    class _Coord:
        async def coordinate_inference(self, request):
            return SimpleNamespace(
                text=f"echo:{request.prompt}",
                tokens_generated=2,
                latency_ms=1.0,
                nodes_involved=["local:test"],
                success=True,
                error=None,
            )

    async def _run():
        from distributed_ai.web_ui import WebUI

        ui = WebUI(_Net(), _Coord(), _Registry(), host="127.0.0.1", port=0)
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
