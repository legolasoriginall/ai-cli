"""Tests for distributed_ai.node module."""
from unittest.mock import MagicMock

import pytest


class TestNodeLazyImport:
    """Tests that distributed_ai.node imports without torch/psutil installed."""

    def test_import_node_without_torch_psutil(self) -> None:
        import distributed_ai.node as node_mod
        assert hasattr(node_mod, "DistributedAI")
        # NodeRole is in distributed_ai.network, not node
        import distributed_ai.network as net_mod
        assert hasattr(net_mod, "NodeRole")

    def test_get_memory_gb_fallback_without_psutil(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """_get_memory_gb should return 8.0 when psutil is not available."""
        import sys

        from distributed_ai.node import DistributedAI
        # Create a minimal DistributedAI instance without starting it
        node = DistributedAI.__new__(DistributedAI)
        node.node_id = "test-node"
        node.role = MagicMock()
        node.role.value = "worker"
        node.bootstrap_nodes = []
        node.web_port = 8080
        node.model_dir = MagicMock()
        # _get_memory_gb imports psutil internally; make the import fail
        # deterministically (psutil may be installed in some envs).
        monkeypatch.setitem(sys.modules, "psutil", None)
        result = node._get_memory_gb()
        assert result == 8.0

    def test_has_gpu_fallback_without_torch(self) -> None:
        """_has_gpu should return False when torch is not available."""
        from distributed_ai.node import DistributedAI
        node = DistributedAI.__new__(DistributedAI)
        node.node_id = "test-node"
        node.role = MagicMock()
        node.role.value = "worker"
        node.bootstrap_nodes = []
        node.web_port = 8080
        node.model_dir = MagicMock()
        # _has_gpu imports torch internally
        # Without torch, it should return False
        result = node._has_gpu()
        assert result is False


class TestNodeRole:
    def test_values(self) -> None:
        from distributed_ai.network import NodeRole
        assert NodeRole.WORKER.value == "worker"
        assert NodeRole.COORDINATOR.value == "coordinator"
        assert NodeRole.CLIENT.value == "client"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
