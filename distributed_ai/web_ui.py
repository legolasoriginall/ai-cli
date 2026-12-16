"""
Web UI for Distributed AI Network
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, cast

try:
    from aiohttp import web
except ImportError:  # pragma: no cover - exercised only without aiohttp
    web = cast(Any, None)

from .coordinator import InferenceCoordinator
from .network import P2PNetwork
from .sharding import ModelRegistry


if web is not None:

    @cast(Any, web.middleware)  # type: ignore[untyped-decorator]
    async def _cors_middleware(request: web.Request,
                               handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
        """Allow browser pages on other origins (e.g. the GitHub Pages chat
        widget) to call this node, including Chrome's Private Network Access
        preflight for public-page -> loopback requests."""
        if request.method == "OPTIONS":
            response: web.StreamResponse = web.Response(status=204)
        else:
            response = await handler(request)
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        if request.headers.get("Access-Control-Request-Private-Network"):
            response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response
else:  # pragma: no cover - exercised only without aiohttp
    _cors_middleware = None


class WebUI:
    """Web interface for interacting with the distributed AI network."""

    def __init__(self, network: P2PNetwork, coordinator: InferenceCoordinator, registry: ModelRegistry,
                 host: str = "0.0.0.0", port: int = 8080):
        self.network = network
        self.coordinator = coordinator
        self.registry = registry
        self.host = host
        self.port = port
        self.app: web.Application | None = None

    def _register_routes(self) -> None:
        """Build the aiohttp application and register routes (testable)."""
        if web is None:
            raise ImportError(
                "WebUI requires aiohttp; install with: pip install -e .[distributed]"
            )
        self._start_time = time.time()
        self.app = web.Application(middlewares=[_cors_middleware])
        self.app.router.add_options("/api/inference", self._preflight)
        self.app.router.add_options("/api/infer", self._preflight)
        self.app.router.add_options("/api/status", self._preflight)
        self.app.router.add_get("/", self._index)
        self.app.router.add_get("/api/status", self._api_status)
        self.app.router.add_get("/api/nodes", self._api_nodes)
        self.app.router.add_get("/api/models", self._api_models)
        self.app.router.add_post("/api/inference", self._api_inference)
        self.app.router.add_post("/api/infer", self._api_inference)
        self.app.router.add_get("/ws", self._websocket_handler)

    async def start(self) -> None:
        """Start the web server"""
        self._register_routes()
        assert self.app is not None

        runner = web.AppRunner(self.app)
        await runner.setup()
        site = web.TCPSite(runner, self.host, self.port)
        await site.start()
        print(f"Web UI started at http://{self.host}:{self.port}")

    async def _preflight(self, request: web.Request) -> web.Response:
        return web.Response(status=204)

    async def _index(self, request: web.Request) -> web.Response:
        """Serve main HTML page"""
        html = self._get_index_html()
        return web.Response(text=html, content_type="text/html")

    async def _api_status(self, request: web.Request) -> web.Response:
        """Get network status"""
        return web.json_response({
            "node_id": self.network.node_id,
            "peers": len(self.network.peers),
            "models": list(self.registry.models.keys()),
            "uptime": time.time() - getattr(self, '_start_time', time.time()),
            "free_cloud": True,
            "endpoint": "/api/inference",
        })

    async def _api_nodes(self, request: web.Request) -> web.Response:
        """Get list of nodes"""
        nodes = []
        for node_id, info in self.network.peers.items():
            nodes.append({
                "node_id": info.node_id,
                "role": info.role.value,
                "models": info.models,
                "shards": len(info.shards),
                "reputation": info.reputation,
                "last_seen": info.last_seen
            })
        return web.json_response({"nodes": nodes})

    async def _api_models(self, request: web.Request) -> web.Response:
        """Get available models"""
        models = []
        for model_id, data in self.registry.models.items():
            locations = self.registry.get_shard_locations(model_id)
            models.append({
                "model_id": model_id,
                "shards": len(data["shards"]),
                "nodes": len(data["nodes"]),
                "locations": {str(k): v for k, v in locations.items()}
            })
        return web.json_response({"models": models})

    async def _api_inference(self, request: web.Request) -> web.Response:
        """Handle inference request from web UI / distributed_provider."""
        try:
            data = await request.json()
            prompt = data.get("prompt", "")
            model_id = data.get("model", "") or "free-auto"
            params = dict(data.get("params") or {})
            # distributed_provider sends these at top level; merge for fallback.
            for key in ("system", "history", "max_tokens", "temperature", "top_p"):
                if key in data and key not in params:
                    params[key] = data[key]

            if not prompt:
                return web.json_response({"error": "Missing prompt"}, status=400)

            from .inference import InferenceRequest

            req = InferenceRequest(
                request_id=str(uuid.uuid4()),
                model_id=model_id,
                prompt=prompt,
                params=params,
                requester_id=self.network.node_id,
                timestamp=time.time(),
                max_tokens=int(params.get("max_tokens", 256)),
                temperature=float(params.get("temperature", 0.7)),
                top_p=float(params.get("top_p", 0.9)),
            )

            response = await self.coordinator.coordinate_inference(req)

            return web.json_response({
                "text": response.text,
                "tokens": response.tokens_generated,
                "latency_ms": response.latency_ms,
                "nodes": response.nodes_involved,
                "success": response.success,
                "error": response.error
            })

        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)

    async def _websocket_handler(self, request: web.Request) -> web.WebSocketResponse:
        """WebSocket for real-time updates.

        Protocol (JSON text frames):
        - {"type": "ping"}            -> {"type": "pong"}
        - {"type": "status"}          -> {"type": "status", ...} network snapshot
        - {"type": "echo", "data": X} -> {"type": "echo", "data": X}
        - invalid JSON                -> {"type": "error", "error": ...}
        """
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                try:
                    data = json.loads(msg.data)
                except (ValueError, TypeError):
                    await ws.send_json({"type": "error", "error": "invalid JSON"})
                    continue
                msg_type = data.get("type") if isinstance(data, dict) else None
                if msg_type == "ping":
                    await ws.send_json({"type": "pong"})
                elif msg_type == "status":
                    await ws.send_json({
                        "type": "status",
                        "node_id": self.network.node_id,
                        "peers": len(self.network.peers),
                        "models": list(self.registry.models.keys()),
                    })
                elif msg_type == "echo":
                    await ws.send_json({"type": "echo", "data": data.get("data")})
                else:
                    await ws.send_json({"type": "error", "error": f"unknown message type: {msg_type!r}"})

        return ws

    def _get_index_html(self) -> str:
        """Return main HTML page"""
        return """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Distributed AI Network</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0d1117; color: #c9d1d9; min-height: 100vh; }  # noqa: E501
        .container { max-width: 1200px; margin: 0 auto; padding: 20px; }
        header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 30px; padding-bottom: 20px; border-bottom: 1px solid #30363d; }  # noqa: E501
        h1 { font-size: 1.5rem; }
        .status { display: flex; gap: 20px; font-size: 0.9rem; }
        .status-item { background: #161b22; padding: 8px 16px; border-radius: 6px; border: 1px solid #30363d; }
        .status-label { color: #8b949e; }
        .status-value { font-weight: 600; }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(350px, 1fr)); gap: 20px; margin-bottom: 30px; }  # noqa: E501
        .card { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 20px; }
        .card h2 { font-size: 1.1rem; margin-bottom: 16px; color: #58a6ff; }
        .model-list { display: flex; flex-direction: column; gap: 8px; }
        .model-item { background: #0d1117; padding: 12px; border-radius: 6px; border: 1px solid #30363d; display: flex; justify-content: space-between; }  # noqa: E501
        .model-name { font-weight: 600; }
        .model-meta { color: #8b949e; font-size: 0.85rem; }
        .chat { background: #161b22; border: 1px solid #30363d; border-radius: 8px; overflow: hidden; }
        .chat-header { padding: 16px; border-bottom: 1px solid #30363d; font-weight: 600; }
        .messages { height: 400px; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 12px; }
        .message { max-width: 80%; padding: 12px 16px; border-radius: 12px; line-height: 1.5; }
        .message.user { background: #238636; color: white; align-self: flex-end; border-bottom-right-radius: 4px; }
        .message.assistant { background: #21262d; color: #c9d1d9; align-self: flex-start; border-bottom-left-radius: 4px; border: 1px solid #30363d; }  # noqa: E501
        .input-area { padding: 16px; border-top: 1px solid #30363d; display: flex; gap: 12px; }
        .input-area select { background: #21262d; color: #c9d1d9; border: 1px solid #30363d; padding: 8px 12px; border-radius: 6px; }  # noqa: E501
        .input-area textarea { flex: 1; background: #0d1117; color: #c9d1d9; border: 1px solid #30363d; padding: 12px; border-radius: 6px; resize: none; min-height: 60px; font-family: inherit; }  # noqa: E501
        .input-area button { background: #238636; color: white; border: none; padding: 12px 24px; border-radius: 6px; cursor: pointer; font-weight: 600; }  # noqa: E501
        .input-area button:disabled { background: #2ea043; cursor: not-allowed; }
        .node-list { display: flex; flex-direction: column; gap: 8px; }
        .node-item { background: #0d1117; padding: 12px; border-radius: 6px; border: 1px solid #30363d; display: flex; justify-content: space-between; align-items: center; }  # noqa: E501
        .node-info { display: flex; flex-direction: column; gap: 4px; }
        .node-name { font-weight: 600; }
        .node-meta { color: #8b949e; font-size: 0.8rem; }
        .badge { background: #238636; color: white; padding: 2px 8px; border-radius: 12px; font-size: 0.75rem; }
        .loading { opacity: 0.6; pointer-events: none; }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>🌐 Distributed AI Network</h1>
            <div class="status">
                <div class="status-item"><span class="status-label">Node</span> <span class="status-value" id="node-id">-</span></div>  # noqa: E501
                <div class="status-item"><span class="status-label">Peers</span> <span class="status-value" id="peer-count">0</span></div>  # noqa: E501
                <div class="status-item"><span class="status-label">Models</span> <span class="status-value" id="model-count">0</span></div>  # noqa: E501
            </div>
        </header>

        <div class="grid">
            <div class="card">
                <h2>🤖 Available Models</h2>
                <div class="model-list" id="models"></div>
            </div>
            <div class="card">
                <h2>🌐 Network Nodes</h2>
                <div class="node-list" id="nodes"></div>
            </div>
        </div>

        <div class="card chat">
            <div class="chat-header">💬 Chat</div>
            <div class="messages" id="messages"></div>
            <div class="input-area">
                <select id="model-select"><option value="">Select model...</option></select>
                <textarea id="prompt" placeholder="Enter your prompt..."></textarea>
                <button id="send-btn" disabled>Send</button>
            </div>
        </div>
    </div>

    <script>
        const ws = new WebSocket(`ws://${location.host}/ws`);
        let selectedModel = '';

        async function fetchStatus() {
            const res = await fetch('/api/status');
            const data = await res.json();
            document.getElementById('node-id').textContent = data.node_id.slice(0, 12) + '...';
            document.getElementById('peer-count').textContent = data.peers;
            document.getElementById('model-count').textContent = data.models.length;
        }

        async function fetchModels() {
            const res = await fetch('/api/models');
            const data = await res.json();
            const container = document.getElementById('models');
            const select = document.getElementById('model-select');
            container.innerHTML = '';
            select.innerHTML = '<option value="">Select model...</option>';
            data.models.forEach(m => {
                const div = document.createElement('div');
                div.className = 'model-item';
                div.innerHTML = `<span class="model-name">${m.model_id}</span><span class="model-meta">${m.shards} shards • ${m.nodes} nodes</span>`;  # noqa: E501
                container.appendChild(div);
                const opt = document.createElement('option');
                opt.value = m.model_id;
                opt.textContent = m.model_id;
                select.appendChild(opt);
            });
        }

        async function fetchNodes() {
            const res = await fetch('/api/nodes');
            const data = await res.json();
            const container = document.getElementById('nodes');
            container.innerHTML = '';
            data.nodes.forEach(n => {
                const div = document.createElement('div');
                div.className = 'node-item';
                div.innerHTML = `
                    <div class="node-info">
                        <span class="node-name">${n.node_id.slice(0,12)}...</span>
                        <span class="node-meta">${n.role} • ${n.models.join(', ') || 'no models'}</span>
                    </div>
                    <span class="badge">${n.shards} shards</span>
                `;
                container.appendChild(div);
            });
        }

        async function sendPrompt() {
            const prompt = document.getElementById('prompt').value.trim();
            const model = document.getElementById('model-select').value;
            if (!prompt || !model) return;

            const btn = document.getElementById('send-btn');
            const messages = document.getElementById('messages');
            btn.disabled = true;

            const userMsg = document.createElement('div');
            userMsg.className = 'message user';
            userMsg.textContent = prompt;
            messages.appendChild(userMsg);
            messages.scrollTop = messages.scrollHeight;

            document.getElementById('prompt').value = '';

            try {
                const res = await fetch('/api/inference', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({prompt, model, params: {}})
                });
                const data = await res.json();

                const assistantMsg = document.createElement('div');
                assistantMsg.className = 'message assistant';
                if (data.success) {
                    assistantMsg.textContent = data.text;
                } else {
                    assistantMsg.textContent = 'Error: ' + (data.error || 'Unknown error');
                    assistantMsg.style.borderColor = '#f85149';
                }
                messages.appendChild(assistantMsg);
                messages.scrollTop = messages.scrollHeight;
            } catch (e) {
                const errMsg = document.createElement('div');
                errMsg.className = 'message assistant';
                errMsg.textContent = 'Error: ' + e.message;
                errMsg.style.borderColor = '#f85149';
                messages.appendChild(errMsg);
            } finally {
                btn.disabled = false;
            }
        }

        document.getElementById('send-btn').addEventListener('click', sendPrompt);
        document.getElementById('prompt').addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendPrompt();
            }
        });
        document.getElementById('model-select').addEventListener('change', (e) => {
            document.getElementById('send-btn').disabled = !e.target.value;
        });

        // Initial load
        fetchStatus();
        fetchModels();
        fetchNodes();
        setInterval(() => { fetchStatus(); fetchNodes(); }, 5000);
    </script>
</body>
</html>
        """
