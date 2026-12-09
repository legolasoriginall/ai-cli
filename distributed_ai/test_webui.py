"""HTTP tests for the distributed AI web UI."""
from unittest.mock import MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer


@pytest.mark.asyncio
async def test_status_endpoint():
    from distributed_ai.web_ui import WebUI

    network = MagicMock()
    network.node_id = "test-node"
    network.peers = {}
    registry = MagicMock()
    registry.models = {}
    ui = WebUI(network, MagicMock(), registry, host="127.0.0.1", port=0)
    app = web.Application()
    app.router.add_get("/api/status", ui._api_status)
    server = TestServer(app)
    client = TestClient(server)
    await client.start_server()
    try:
        resp = await client.get("/api/status")
        assert resp.status == 200
        data = await resp.json()
        assert isinstance(data, dict)
        assert data["node_id"] == "test-node"
    finally:
        await client.close()
