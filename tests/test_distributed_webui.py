"""HTTP tests for distributed_ai.web_ui endpoints."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest

# Optional test deps (distributed_ai's own requirements): skip cleanly in
# lite environments instead of breaking collection of the whole suite.
pytest.importorskip("aiohttp", reason="aiohttp is an optional test dep")
pytest.importorskip("pytest_asyncio", reason="pytest-asyncio is an optional test dep")

from aiohttp import test_utils  # noqa: E402

from distributed_ai.web_ui import WebUI  # noqa: E402
from distributed_ai.coordinator import InferenceCoordinator  # noqa: E402
from distributed_ai.network import P2PNetwork  # noqa: E402
from distributed_ai.sharding import ModelRegistry  # noqa: E402


class FakeNetwork:
    node_id = "node-test-1234"
    peers: dict[str, Any] = {}


class FakeRegistry:
    def __init__(self) -> None:
        self.models: dict[str, Any] = {"m1": {"shards": [0]}}

    def get_shard_locations(self, model_id: str) -> dict[int, list[str]]:
        return {0: ["node-test-1234"]}


class FakeCoordinator:
    def __init__(self) -> None:
        self.coordinate_inference = AsyncMock(
            return_value=SimpleNamespace(
                text="hello world",
                tokens_generated=5,
                latency_ms=12.5,
                nodes_involved=["node-test-1234"],
                success=True,
                error=None,
            )
        )


@pytest.fixture
def ui() -> WebUI:
    return WebUI(cast(P2PNetwork, FakeNetwork()), cast(InferenceCoordinator, FakeCoordinator()),
                 cast(ModelRegistry, FakeRegistry()), host="127.0.0.1", port=0)


@pytest.mark.asyncio
async def test_api_status(ui: WebUI) -> None:
    ui._register_routes()
    async with test_utils.TestClient(test_utils.TestServer(cast(Any, ui.app))) as client:
        resp = await client.get("/api/status")
        assert resp.status == 200
        data = await resp.json()
        assert data["node_id"] == "node-test-1234"
        assert data["peers"] == 0
        assert data["models"] == ["m1"]


@pytest.mark.asyncio
async def test_api_inference_success(ui: WebUI) -> None:
    ui._register_routes()
    async with test_utils.TestClient(test_utils.TestServer(cast(Any, ui.app))) as client:
        resp = await client.post(
            "/api/inference",
            json={"prompt": "hi", "model": "m1", "params": {}},
        )
        assert resp.status == 200
        data = await resp.json()
        assert data["success"] is True
        assert data["text"] == "hello world"
        assert data["tokens"] == 5


@pytest.mark.asyncio
async def test_api_infer_alias(ui: WebUI) -> None:
    ui._register_routes()
    async with test_utils.TestClient(test_utils.TestServer(cast(Any, ui.app))) as client:
        resp = await client.post(
            "/api/infer",
            json={"prompt": "hi", "model": "m1", "params": {}},
        )
        assert resp.status == 200
        data = await resp.json()
        assert data["success"] is True


@pytest.mark.asyncio
async def test_cors_preflight_and_headers(ui: WebUI) -> None:
    """Browser pages on other origins (GitHub Pages chat) must be able to call the node."""
    ui._register_routes()
    async with test_utils.TestClient(test_utils.TestServer(cast(Any, ui.app))) as client:
        resp = await client.options(
            "/api/inference",
            headers={
                "Origin": "https://legolasoriginall.github.io",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        assert resp.status == 204
        assert resp.headers["Access-Control-Allow-Origin"] == "*"
        assert "POST" in resp.headers["Access-Control-Allow-Methods"]
        assert resp.headers["Access-Control-Allow-Private-Network"] == "true"
        # Plain responses carry the CORS headers too.
        resp2 = await client.post(
            "/api/inference",
            json={"prompt": "hi"},
            headers={"Origin": "https://legolasoriginall.github.io"},
        )
        assert resp2.status == 200
        assert resp2.headers["Access-Control-Allow-Origin"] == "*"


@pytest.mark.asyncio
async def test_api_inference_missing_fields(ui: WebUI) -> None:
    ui._register_routes()
    async with test_utils.TestClient(test_utils.TestServer(cast(Any, ui.app))) as client:
        # prompt is required
        resp = await client.post("/api/inference", json={"model": "m1"})
        assert resp.status == 400
        data = await resp.json()
        assert "prompt" in data["error"].lower()
        # model defaults to free-auto when omitted
        resp2 = await client.post("/api/inference", json={"prompt": "hi"})
        assert resp2.status == 200
        body = await resp2.json()
        assert body["success"] is True
        req = cast(Any, cast(AsyncMock, ui.coordinator.coordinate_inference).await_args).args[0]
        assert req.model_id == "free-auto"
