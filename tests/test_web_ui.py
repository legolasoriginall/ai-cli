"""Tests for distributed_ai.web_ui.

The HTTP-level tests need aiohttp (optional `distributed` extra) and are
skipped when it is not installed; the lazy-import and HTML tests always run.
"""

import asyncio
import importlib.util
import time
from collections.abc import Coroutine
from typing import Any, TypeVar, cast

import pytest

from distributed_ai.coordinator import InferenceCoordinator
from distributed_ai.inference import InferenceRequest, InferenceResponse
from distributed_ai.network import NodeInfo, NodeRole, P2PNetwork
from distributed_ai.sharding import ModelRegistry
from distributed_ai.web_ui import WebUI

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None


class FakeCoordinator:
    """Minimal coordinator double recording the last request."""

    def __init__(self, fail: bool = False) -> None:
        self.last_request: InferenceRequest | None = None
        self.fail = fail

    async def coordinate_inference(self, request: InferenceRequest) -> InferenceResponse:
        self.last_request = request
        if self.fail:
            raise RuntimeError("coordinator down")
        return InferenceResponse(
            request_id=request.request_id,
            model_id=request.model_id,
            text="generated text",
            tokens_generated=7,
            latency_ms=12.5,
            nodes_involved=["node-a"],
            success=True,
            error=None,
        )


class FakeNetwork:
    def __init__(self) -> None:
        self.node_id = "test-node-123"
        self.peers: dict[str, NodeInfo] = {
            "peer-1": NodeInfo(
                node_id="peer-1",
                peer_id="peer-1",
                role=NodeRole.WORKER,
                address="/ip4/127.0.0.1/tcp/4001",
                models=["m1"],
                shards=[],
                capabilities={},
                last_seen=time.time(),
                reputation=0.9,
            )
        }


@pytest.fixture()
def registry() -> ModelRegistry:
    from distributed_ai.sharding import ModelShard

    reg = ModelRegistry()
    shard = ModelShard(
        model_id="m1",
        shard_index=0,
        total_shards=1,
        layer_range=(0, 32),
        size_mb=10.0,
        checkpoint_hash="abc",
        required_memory_mb=100.0,
    )
    reg.register_node_shards("node-a", [shard])
    return reg


@pytest.fixture()
def ui(registry: ModelRegistry) -> WebUI:
    return WebUI(cast(P2PNetwork, FakeNetwork()), cast(InferenceCoordinator, FakeCoordinator()),
                 registry, host="127.0.0.1", port=0)


_T = TypeVar("_T")


def _run(coro: Coroutine[Any, Any, _T]) -> _T:
    return asyncio.run(coro)


class TestLazyImport:
    def test_import_without_aiohttp(self) -> None:
        import distributed_ai.web_ui as web_ui

        assert hasattr(web_ui, "WebUI")
        if not HAS_AIOHTTP:
            assert getattr(web_ui, "web", "missing") is None

    def test_webui_requires_aiohttp_when_missing(self, ui: WebUI) -> None:
        if HAS_AIOHTTP:
            pytest.skip("aiohttp is installed")
        with pytest.raises(ImportError, match="aiohttp"):
            ui._register_routes()


class TestIndexHtml:
    def test_html_contains_expected_sections(self, ui: WebUI) -> None:
        html = ui._get_index_html()
        assert "<!DOCTYPE html>" in html
        assert "Distributed AI Network" in html
        assert 'id="prompt"' in html
        assert 'id="model-select"' in html
        assert 'id="messages"' in html


@pytest.mark.skipif(not HAS_AIOHTTP, reason="requires aiohttp (pip install -e .[distributed])")
class TestWebUIHttp:
    """Real HTTP tests via aiohttp's in-process test utilities.

    Runs each scenario with asyncio.run() so no pytest-asyncio plugin is
    needed in the lite test environment.
    """

    def _make_ui(self, registry: ModelRegistry) -> tuple[WebUI, FakeCoordinator]:
        coordinator = FakeCoordinator()
        ui = WebUI(cast(P2PNetwork, FakeNetwork()), cast(InferenceCoordinator, coordinator),
                   registry, host="127.0.0.1", port=0)
        ui._register_routes()
        return ui, coordinator

    def test_index_and_status(self, registry: ModelRegistry) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        ui, _ = self._make_ui(registry)
        assert ui.app is not None

        async def scenario() -> None:
            client = TestClient(TestServer(ui.app))
            await client.start_server()
            try:
                resp = await client.get("/")
                assert resp.status == 200
                assert "Distributed AI Network" in await resp.text()
                resp = await client.get("/api/status")
                assert resp.status == 200
                data = await resp.json()
                assert data["node_id"] == "test-node-123"
                assert data["peers"] == 1
                assert data["models"] == ["m1"]
                assert data["free_cloud"] is True
            finally:
                await client.close()

        _run(scenario())

    def test_nodes_and_models(self, registry: ModelRegistry) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        ui, _ = self._make_ui(registry)
        assert ui.app is not None

        async def scenario() -> None:
            client = TestClient(TestServer(ui.app))
            await client.start_server()
            try:
                nodes = await (await client.get("/api/nodes")).json()
                assert nodes["nodes"][0]["node_id"] == "peer-1"
                assert nodes["nodes"][0]["role"] == NodeRole.WORKER.value
                models = await (await client.get("/api/models")).json()
                assert models["models"][0]["model_id"] == "m1"
                assert models["models"][0]["shards"] == 1
            finally:
                await client.close()

        _run(scenario())

    def test_inference_success_and_validation(self, registry: ModelRegistry) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        ui, coordinator = self._make_ui(registry)
        assert ui.app is not None

        async def scenario() -> None:
            client = TestClient(TestServer(ui.app))
            await client.start_server()
            try:
                resp = await client.post(
                    "/api/inference",
                    json={"prompt": "hello", "model": "m1", "params": {"temperature": 0.3}},
                )
                assert resp.status == 200
                data = await resp.json()
                assert data["text"] == "generated text"
                assert data["tokens"] == 7
                assert data["success"] is True
                assert coordinator.last_request is not None
                assert coordinator.last_request.prompt == "hello"
                assert coordinator.last_request.temperature == 0.3

                resp = await client.post("/api/inference", json={"model": "m1"})
                assert resp.status == 400
                assert (await resp.json())["error"] == "Missing prompt"
            finally:
                await client.close()

        _run(scenario())

    def test_cors_headers_and_preflight(self, registry: ModelRegistry) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        ui, _ = self._make_ui(registry)
        assert ui.app is not None

        async def scenario() -> None:
            client = TestClient(TestServer(ui.app))
            await client.start_server()
            try:
                resp = await client.get("/api/status")
                assert resp.headers.get("Access-Control-Allow-Origin") == "*"
                preflight = await client.options("/api/inference")
                assert preflight.status == 204
                assert preflight.headers.get("Access-Control-Allow-Origin") == "*"
            finally:
                await client.close()

        _run(scenario())

    def test_websocket_ping_status_echo_and_errors(self, registry: ModelRegistry) -> None:
        import json

        from aiohttp.test_utils import TestClient, TestServer

        ui, _ = self._make_ui(registry)
        assert ui.app is not None

        async def scenario() -> None:
            client = TestClient(TestServer(ui.app))
            await client.start_server()
            try:
                async with client.ws_connect("/ws") as ws:
                    await ws.send_str(json.dumps({"type": "ping"}))
                    msg = await ws.receive_json(timeout=5)
                    assert msg == {"type": "pong"}

                    await ws.send_str(json.dumps({"type": "status"}))
                    msg = await ws.receive_json(timeout=5)
                    assert msg["type"] == "status"
                    assert msg["node_id"] == "test-node-123"
                    assert msg["models"] == ["m1"]

                    await ws.send_str(json.dumps({"type": "echo", "data": {"x": 1}}))
                    msg = await ws.receive_json(timeout=5)
                    assert msg == {"type": "echo", "data": {"x": 1}}

                    await ws.send_str("not json at all")
                    msg = await ws.receive_json(timeout=5)
                    assert msg["type"] == "error"
                    assert "invalid JSON" in msg["error"]

                    await ws.send_str(json.dumps({"type": "bogus"}))
                    msg = await ws.receive_json(timeout=5)
                    assert msg["type"] == "error"
                    assert "unknown message type" in msg["error"]
            finally:
                await client.close()

        _run(scenario())
