"""
Main Entry Point for Distributed AI Node
"""

import asyncio
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from .network import P2PNetwork, NodeRole
from .sharding import ModelRegistry
from .coordinator import InferenceCoordinator
try:
    from .web_ui import WebUI
except ImportError:  # pragma: no cover - optional dep
    WebUI = None  # type: ignore[assignment,misc]
from dataclasses import asdict

from .network import NodeInfo

logger = logging.getLogger(__name__)


class DistributedAI:
    """Main entry point for the distributed AI node."""

    def __init__(self, node_id: str | None = None, role: NodeRole = NodeRole.WORKER,
                 bootstrap_nodes: list[str] | None = None,
                 web_port: int = 8080,
                 model_dir: str = "./models") -> None:
        self.node_id = node_id or f"node-{uuid.uuid4().hex[:8]}"
        self.role = role
        self.bootstrap_nodes = bootstrap_nodes or []
        self.web_port = web_port
        self.model_dir = Path(model_dir)

        # Core components
        self.network: Any = P2PNetwork(self.node_id, bootstrap_nodes=self.bootstrap_nodes)
        self.registry = ModelRegistry()
        self.coordinator = InferenceCoordinator(self.network, self.registry, self.node_id)
        self.web_ui = WebUI(self.network, self.coordinator, self.registry, port=web_port) if WebUI is not None else None

        self.running = False

    async def start(self) -> None:
        """Start the distributed AI node"""
        logger.info(f"Starting Distributed AI node: {self.node_id} ({self.role.value})")
        self.running = True

        # Start P2P network
        await self.network.start()

        # Start web UI
        if self.web_ui:
            await self.web_ui.start()

        # If worker, announce available models/shards
        if self.role in (NodeRole.WORKER, NodeRole.COORDINATOR):
            await self._announce_capabilities()

        logger.info(f"Node {self.node_id} started successfully")
        if self.web_ui:
            logger.info(f"Web UI: http://localhost:{self.web_ui.port}")
            logger.info("Free AI cloud endpoint: POST /api/inference {\"prompt\":\"...\"}")
        else:
            logger.warning("Web UI unavailable (aiohttp not installed). Install aiohttp to serve inference.")

    async def _announce_capabilities(self) -> None:
        """Announce this node's models and shards to the network"""
        models = self._scan_models()
        shards: list[Any] = []  # In real implementation, load actual shards

        node_info = NodeInfo(
            node_id=self.node_id,
            peer_id=self.node_id,
            role=self.role,
            address=self.network.listen_addr,
            models=models,
            shards=shards,
            capabilities={
                "cpu_cores": os.cpu_count(),
                "memory_gb": self._get_memory_gb(),
                "has_gpu": self._has_gpu(),
            }
        )

        await self.network.broadcast("node_info", asdict(node_info))

    def _scan_models(self) -> list[str]:
        """Scan model directory for available models"""
        models = []
        if self.model_dir.exists():
            for item in self.model_dir.iterdir():
                if item.is_dir():
                    models.append(item.name)
        return models

    def _get_memory_gb(self) -> float:
        """Get system memory in GB"""
        try:
            import psutil

            return float(psutil.virtual_memory().total / (1024**3))
        except Exception:
            return 8.0

    def _has_gpu(self) -> bool:
        """Check if GPU is available"""
        try:
            import torch

            return bool(torch.cuda.is_available())
        except Exception:
            return False

    async def stop(self) -> None:
        """Stop the node"""
        logger.info(f"Stopping node {self.node_id}")
        self.running = False
        await self.network.stop()


async def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Distributed AI Network Node")
    parser.add_argument("--node-id", help="Unique node identifier")
    parser.add_argument("--role", choices=["client", "worker", "coordinator", "bootstrap"],
                        default="worker", help="Node role")
    parser.add_argument("--bootstrap", action="append", help="Bootstrap node addresses")
    parser.add_argument("--web-port", type=int, default=8080, help="Web UI port")
    parser.add_argument("--model-dir", default="./models", help="Model directory")

    args = parser.parse_args()

    role = NodeRole(args.role)
    node = DistributedAI(
        node_id=args.node_id,
        role=role,
        bootstrap_nodes=args.bootstrap,
        web_port=args.web_port,
        model_dir=args.model_dir
    )

    try:
        await node.start()
        while node.running:
            await asyncio.sleep(1)
    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        await node.stop()


if __name__ == "__main__":
    asyncio.run(main())
