"""
Tests for Distributed AI Network
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from distributed_ai.network import P2PNetwork, NodeRole, NodeInfo, ModelShard
from distributed_ai.sharding import ModelSharder, ModelRegistry
from distributed_ai.coordinator import InferenceCoordinator, InferenceRequest, InferenceResponse


class TestModelSharder:
    """Tests for model sharding"""

    def test_shard_model_even(self):
        """Test sharding with even layer division"""
        shards = ModelSharder.shard_model("test-model", 4, {"num_layers": 32})
        assert len(shards) == 4
        assert shards[0].layer_range == (0, 8)
        assert shards[1].layer_range == (8, 16)
        assert shards[2].layer_range == (16, 24)
        assert shards[3].layer_range == (24, 32)

    def test_shard_model_uneven(self):
        """Test sharding with uneven layer division"""
        shards = ModelSharder.shard_model("test-model", 3, {"num_layers": 10})
        assert len(shards) == 3
        assert shards[0].layer_range == (0, 3)
        assert shards[1].layer_range == (3, 6)
        assert shards[2].layer_range == (6, 10)

    def test_shard_model_single_shard(self):
        """Test sharding with single shard"""
        shards = ModelSharder.shard_model("test-model", 1, {"num_layers": 12})
        assert len(shards) == 1
        assert shards[0].layer_range == (0, 12)


class TestModelRegistry:
    """Tests for model registry"""

    def setup_method(self):
        self.registry = ModelRegistry()

    def test_register_node_shards(self):
        """Test registering shards for a node"""
        from distributed_ai.network import ModelShard
        shards = [
            ModelShard("model1", 0, 2, (0, 16), 100, "hash1", 512),
            ModelShard("model1", 1, 2, (16, 32), 100, "hash2", 512),
        ]
        self.registry.register_node_shards("node1", shards)

        assert "node1" in self.registry.node_shards
        assert "model1" in self.registry.models
        assert len(self.registry.models["model1"]["shards"]) == 2
        assert len(self.registry.models["model1"]["nodes"]) == 1

    def test_unregister_node(self):
        """Test unregistering a node"""
        from distributed_ai.network import ModelShard
        shards = [ModelShard("model1", 0, 1, (0, 32), 100, "hash1", 512)]
        self.registry.register_node_shards("node1", shards)
        self.registry.unregister_node("node1")

        assert "node1" not in self.registry.node_shards
        assert "model1" not in self.registry.models

    def test_get_shard_locations(self):
        """Test getting shard locations"""
        from distributed_ai.network import ModelShard
        shards1 = [ModelShard("model1", 0, 2, (0, 16), 100, "hash1", 512)]
        shards2 = [ModelShard("model1", 1, 2, (16, 32), 100, "hash2", 512)]
        self.registry.register_node_shards("node1", shards1)
        self.registry.register_node_shards("node2", shards2)

        locations = self.registry.get_shard_locations("model1")
        assert 0 in locations
        assert 1 in locations
        assert "node1" in locations[0]
        assert "node2" in locations[1]

    def test_find_best_node_for_shard(self):
        """Test finding best node for a shard"""
        from distributed_ai.network import ModelShard
        shard1 = ModelShard("model1", 0, 1, (0, 32), 100, "hash1", 512)
        shard1.reputation = 0.9
        shard2 = ModelShard("model1", 0, 1, (0, 32), 100, "hash2", 512)
        shard2.reputation = 0.5

        self.registry.register_node_shards("node1", [shard1])
        self.registry.register_node_shards("node2", [shard2])

        best = self.registry.find_best_node_for_shard("model1", 0)
        assert best == "node1"  # Higher reputation


class TestInferenceCoordinator:
    """Tests for inference coordinator"""

    def setup_method(self):
        self.network = MagicMock(spec=["send", "broadcast", "on"])
        self.network.peers = {}
        self.registry = ModelRegistry()
        self.coordinator = InferenceCoordinator(self.network, self.registry, "test-node")

    @pytest.mark.asyncio
    async def test_coordinate_inference_no_model(self):
        """Test inference with unavailable model"""
        request = InferenceRequest(
            request_id="test-1",
            model_id="nonexistent",
            prompt="Hello",
            params={},
            requester_id="test-node",
            timestamp=0
        )

        response = await self.coordinator.coordinate_inference(request)
        assert not response.success
        assert "not available" in response.error

    @pytest.mark.asyncio
    async def test_coordinate_inference_success(self):
        """Test successful inference coordination"""
        # Setup registry with model
        from distributed_ai.network import ModelShard
        shards = [
            ModelShard("model1", 0, 2, (0, 16), 100, "hash1", 512),
            ModelShard("model1", 1, 2, (16, 32), 100, "hash2", 512),
        ]
        self.registry.register_node_shards("worker1", shards[:1])
        self.registry.register_node_shards("worker2", shards[1:])

        # Mock network send to capture request
        request_data = {}
        async def mock_send(peer_id, msg_type, payload):
            if msg_type == "inference_request":
                # Simulate worker response
                self.coordinator.pending_requests[payload["request_id"]].set_result({
                    "success": True,
                    "output": f"[Shard {payload['shard_index']}] {payload['input']}",
                    "tokens": 5
                })
        self.network.send = mock_send

        request = InferenceRequest(
            request_id="test-1",
            model_id="model1",
            prompt="Hello world",
            params={},
            requester_id="test-node",
            timestamp=0
        )

        response = await self.coordinator.coordinate_inference(request)
        assert response.success
        assert "Shard 0" in response.text
        assert "Shard 1" in response.text
        assert len(response.nodes_involved) == 2


class TestNetwork:
    """Tests for P2P network"""

    @pytest.mark.asyncio
    async def test_network_start_stop(self):
        """Test network start and stop"""
        network = P2PNetwork("test-node", bootstrap_nodes=[])
        await network.start()
        assert network.running
        await network.stop()
        assert not network.running

    def test_message_handlers(self):
        """Test message handler registration"""
        network = P2PNetwork("test-node")
        handler = AsyncMock()
        network.on("test_msg", handler)
        assert "test_msg" in network.message_handlers


class TestDistributedAI:
    """Integration tests for DistributedAI node"""

    @pytest.mark.asyncio
    async def test_node_lifecycle(self):
        """Test node start and stop"""
        with patch("distributed_ai.node.P2PNetwork.start", new_callable=AsyncMock), \
             patch("distributed_ai.node.WebUI.start", new_callable=AsyncMock):

            from distributed_ai.node import DistributedAI
            from distributed_ai.network import NodeRole

            node = DistributedAI(node_id="test-node", role=NodeRole.WORKER)
            await node.start()
            assert node.running
            await node.stop()
            assert not node.running


if __name__ == "__main__":
    pytest.main([__file__, "-v"])