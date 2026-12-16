"""End-to-end test: publish via MarketplaceAPI, then see the model in WebUI.

Both servers run in-process (aiohttp test utils) with fakes for the
coordinator/network, so no real network, ports or event-loop plugin are
needed. The bridge between the two components is the P2P broadcast: the
marketplace emits ``marketplace_model_list`` and the WebUI side registers
the model in its ModelRegistry (mirroring how a real node handles it).
"""

import asyncio
import importlib.util
import json
from collections.abc import Coroutine
from pathlib import Path
from typing import Any, TypeVar

import pytest

try:
    pytest.importorskip("cryptography", reason="e2e tests need cryptography (absent in CI lite env)")
except ImportError:
    pytest.skip("cryptography is present but unusable in this environment", allow_module_level=True)

from distributed_ai.incentives import Account, TokenEconomy
from distributed_ai.inference import InferenceRequest, InferenceResponse
from distributed_ai.marketplace import (
    LicenseType,
    MarketplaceAPI,
    ModelCategory,
    ModelFormat,
    ModelMarketplace,
)
from distributed_ai.network import NodeInfo
from distributed_ai.sharding import ModelRegistry, ModelShard
from distributed_ai.web_ui import WebUI

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None

_T = TypeVar("_T")


def _run(coro: Coroutine[Any, Any, _T]) -> _T:
    return asyncio.run(coro)


class FakeCoordinator:
    def __init__(self) -> None:
        self.last_request: InferenceRequest | None = None

    async def coordinate_inference(self, request: InferenceRequest) -> InferenceResponse:
        self.last_request = request
        return InferenceResponse(
            request_id=request.request_id,
            model_id=request.model_id,
            text=f"echo: {request.prompt}",
            tokens_generated=len(request.prompt.split()),
            latency_ms=1.0,
            nodes_involved=["ui-node"],
            success=True,
            error=None,
        )


class FakeNetwork:
    """One fake serving both components: marketplace broadcasts, WebUI reads."""

    def __init__(self) -> None:
        self.node_id = "ui-node"
        self.peers: dict[str, NodeInfo] = {}
        self.broadcasts: list[tuple[str, dict[str, Any]]] = []

    async def broadcast(self, msg_type: str, payload: dict[str, Any]) -> None:
        self.broadcasts.append((msg_type, payload))


def _model_payload(model_id: str = "e2e-llm") -> dict[str, Any]:
    return {
        "model_id": model_id,
        "name": "E2E LLM",
        "description": "Published through the marketplace API in tests",
        "version": "1.0.0",
        "author": "alice",
        "author_address": "aiAliceSeller",
        "category": ModelCategory.LLM.value,
        "format": ModelFormat.GGUF.value,
        "license": LicenseType.MIT.value,
        "tags": ["e2e"],
        "price_per_inference": 10,
        "free_tier_limit": 0,
    }


@pytest.mark.skipif(not HAS_AIOHTTP, reason="requires aiohttp (pip install -e .[distributed])")
class TestMarketplaceToWebUI:
    def test_publish_via_api_then_visible_in_webui(self, tmp_path: Path) -> None:
        from aiohttp.test_utils import TestClient, TestServer

        economy = TokenEconomy(initial_supply=100_000_000, stake_threshold=1000)
        economy.accounts["aiAliceSeller"] = Account(address="aiAliceSeller", public_key=b"")
        network = FakeNetwork()
        marketplace = ModelMarketplace(economy, network, storage_dir=str(tmp_path / "market"))  # type: ignore[arg-type]
        api = MarketplaceAPI(marketplace)

        registry = ModelRegistry()
        coordinator = FakeCoordinator()
        ui = WebUI(network, coordinator, registry, host="127.0.0.1", port=0)  # type: ignore[arg-type]
        ui._register_routes()
        assert api.app is not None
        assert ui.app is not None

        async def scenario() -> None:
            market_client = TestClient(TestServer(api.app))
            ui_client = TestClient(TestServer(ui.app))
            await market_client.start_server()
            await ui_client.start_server()
            try:
                # 1. Publish through the marketplace API.
                resp = await market_client.post("/api/models", json=_model_payload())
                assert resp.status == 200
                created = await resp.json()
                assert created["model_id"] == "e2e-llm"
                assert created["success"] is True

                # Let the scheduled broadcast task run.
                await asyncio.sleep(0)
                await asyncio.sleep(0)

                # 2. The marketplace broadcast the new listing.
                listings = [p for kind, p in network.broadcasts if kind == "marketplace_model_list"]
                assert len(listings) == 1
                assert listings[0]["model_id"] == "e2e-llm"
                assert listings[0]["name"] == "E2E LLM"

                # 3. Bridge: a real node would register the broadcast model
                #    in its registry; do the same here.
                for payload in listings:
                    shard = ModelShard(
                        model_id=payload["model_id"],
                        shard_index=0,
                        total_shards=1,
                        layer_range=(0, 32),
                        size_mb=10.0,
                        checkpoint_hash="e2e",
                        required_memory_mb=100.0,
                    )
                    registry.register_node_shards("seller-node", [shard])

                # 4. The model is now visible through the WebUI API.
                resp = await ui_client.get("/api/models")
                assert resp.status == 200
                models = await resp.json()
                assert [m["model_id"] for m in models["models"]] == ["e2e-llm"]
                assert models["models"][0]["nodes"] == 1

                resp = await ui_client.get("/api/status")
                status = await resp.json()
                assert status["models"] == ["e2e-llm"]

                # 5. The WebSocket status snapshot agrees.
                async with ui_client.ws_connect("/ws") as ws:
                    await ws.send_str(json.dumps({"type": "status"}))
                    msg = await ws.receive_json(timeout=5)
                    assert msg["type"] == "status"
                    assert msg["models"] == ["e2e-llm"]

                # 6. Inference for the published model flows through WebUI.
                resp = await ui_client.post(
                    "/api/inference",
                    json={"prompt": "hello e2e", "model": "e2e-llm"},
                )
                assert resp.status == 200
                data = await resp.json()
                assert data["text"] == "echo: hello e2e"
                assert data["success"] is True
                assert coordinator.last_request is not None
                assert coordinator.last_request.model_id == "e2e-llm"

                # 7. And the model is still listed by the marketplace API.
                resp = await market_client.get("/api/models/e2e-llm")
                assert resp.status == 200
                assert (await resp.json())["name"] == "E2E LLM"
            finally:
                await market_client.close()
                await ui_client.close()

        _run(scenario())
