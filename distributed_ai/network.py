"""
P2P Network Layer for Distributed AI
"""

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Set, Any, Callable, Dict

logger = logging.getLogger(__name__)

# Try to import libp2p
try:
    from libp2p import new_node
    HAS_LIBP2P = True
except ImportError:
    HAS_LIBP2P = False


class NodeRole(Enum):
    CLIENT = "client"
    WORKER = "worker"
    COORDINATOR = "coordinator"
    BOOTSTRAP = "bootstrap"


@dataclass(slots=True)
class NodeInfo:
    node_id: str
    peer_id: str
    role: NodeRole
    address: str
    models: List[str] = field(default_factory=list)
    shards: List = field(default_factory=list)
    capabilities: Dict[str, Any] = field(default_factory=dict)
    last_seen: float = field(default_factory=time.time)
    reputation: float = 1.0


@dataclass(slots=True)
class ModelShard:
    model_id: str
    shard_index: int
    total_shards: int
    layer_range: tuple
    size_mb: float
    checkpoint_hash: str
    required_memory_mb: float
    reputation: float = 1.0


class P2PNetwork:
    """
    P2P network layer for distributed AI.
    Uses libp2p if available, otherwise falls back to WebSocket-based mesh.
    """

    def __init__(self, node_id: str, listen_addr: str = "/ip4/0.0.0.0/tcp/0",
                 bootstrap_nodes: List[str] = None):
        self.node_id = node_id
        self.listen_addr = listen_addr
        self.bootstrap_nodes = bootstrap_nodes or []
        self.peers: Dict[str, NodeInfo] = {}
        self.message_handlers: Dict[str, Callable] = {}
        self.running = False
        self._node = None
        self._host = None
        self._ws_server = None

        # Message types
        self.MSG_PING = "ping"
        self.MSG_PONG = "pong"
        self.MSG_DISCOVER = "discover"
        self.MSG_NODE_INFO = "node_info"
        self.MSG_INFERENCE_REQUEST = "inference_request"
        self.MSG_INFERENCE_RESPONSE = "inference_response"
        self.MSG_SHARD_ASSIGNMENT = "shard_assignment"
        self.MSG_MODEL_ANNOUNCE = "model_announce"
        self.MSG_HEARTBEAT = "heartbeat"

    async def start(self):
        """Start the P2P network"""
        self.running = True
        logger.info(f"Starting P2P network for node {self.node_id}")

        if HAS_LIBP2P:
            await self._start_libp2p()
        else:
            await self._start_fallback()

        # Connect to bootstrap nodes
        for bootstrap_addr in self.bootstrap_nodes:
            await self.connect(bootstrap_addr)

        # Start heartbeat
        asyncio.create_task(self._heartbeat_loop())

    async def _start_libp2p(self):
        """Start using libp2p"""
        try:
            self._node = await new_node()
            self._host = self._node.get_host()
            await self._host.start()

            # Set up protocol handlers
            for msg_type in [self.MSG_PING, self.MSG_DISCOVER, self.MSG_INFERENCE_REQUEST]:
                self._host.set_stream_handler(
                    f"/distributed-ai/{msg_type}/1.0.0",
                    self._handle_stream
                )

            logger.info(f"libp2p node started: {self._host.get_id()}")

        except Exception as e:
            logger.error(f"Failed to start libp2p: {e}, falling back")
            await self._start_fallback()

    async def _start_fallback(self):
        """Start fallback WebSocket-based mesh network"""
        try:
            import websockets
        except ImportError:
            logger.error("websockets not installed, cannot start fallback")
            return

        self._ws_server = await websockets.serve(
            self._ws_handler,
            "0.0.0.0",
            0
        )
        port = list(self._ws_server.sockets)[0].getsockname()[1]
        self.listen_addr = f"/ip4/0.0.0.0/tcp/{port}/ws"
        logger.info(f"Fallback WebSocket server started on port {port}")

        # Connect to bootstrap nodes via WebSocket
        for addr in self.bootstrap_nodes:
            asyncio.create_task(self._connect_ws(addr))

    async def _ws_handler(self, websocket, path):
        """Handle incoming WebSocket connections"""
        try:
            async for message in websocket:
                data = json.loads(message)
                await self._handle_message(data, websocket)
        except Exception as e:
            logger.debug(f"WS connection error: {e}")

    async def _connect_ws(self, addr: str):
        """Connect to a bootstrap node via WebSocket"""
        import websockets
        try:
            ws_url = addr.replace("/ip4/", "ws://").replace("/tcp/", ":").replace("/ws", "")
            websocket = await websockets.connect(ws_url)
            await websocket.send(json.dumps({
                "type": "discover",
                "node_id": self.node_id,
                "address": self.listen_addr
            }))
        except Exception as e:
            logger.debug(f"Failed to connect to {addr}: {e}")

    async def _handle_stream(self, stream):
        """Handle libp2p stream"""
        pass

    async def _handle_message(self, data: dict, sender):
        """Handle incoming message"""
        msg_type = data.get("type")
        handler = self.message_handlers.get(msg_type)
        if handler:
            await handler(data, sender)
        else:
            logger.debug(f"No handler for message type: {msg_type}")

    def on(self, msg_type: str, handler: Callable):
        """Register message handler"""
        self.message_handlers[msg_type] = handler

    async def connect(self, addr: str):
        """Connect to a peer"""
        logger.info(f"Connecting to {addr}")

    async def send(self, peer_id: str, msg_type: str, payload: dict):
        """Send message to peer"""
        message = {
            "type": msg_type,
            "from": self.node_id,
            "timestamp": time.time(),
            "payload": payload
        }
        # Implementation depends on transport

    async def broadcast(self, msg_type: str, payload: dict):
        """Broadcast to all connected peers"""
        for peer_id in self.peers:
            await self.send(peer_id, msg_type, payload)

    async def _heartbeat_loop(self):
        """Send periodic heartbeats"""
        while self.running:
            await asyncio.sleep(30)
            await self.broadcast("heartbeat", {
                "node_id": self.node_id,
                "timestamp": time.time()
            })

    async def stop(self):
        """Stop the network"""
        self.running = False
        if self._ws_server:
            self._ws_server.close()
            await self._ws_server.wait_closed()


# ============================================================================
# Supporting classes (included here to avoid circular imports)
# ============================================================================

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Set, Any, Callable