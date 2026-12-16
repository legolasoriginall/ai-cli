"""
Integration Tests for Full Distributed AI Stack

Tests the complete distributed AI network including:
- P2P network connectivity
- Model sharding and inference
- Encryption/decryption
- Token incentives
- WebRTC signaling
- PWA service worker
- Federated learning coordination
"""

import json
import time
import logging
import tempfile
import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import sys
from typing import Any, Iterator
sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    pytest.importorskip("torch", reason="integration tests need torch (absent in CI by design)")
    pytest.importorskip("cryptography", reason="integration tests need cryptography (absent in CI)")
except ImportError:
    # A broken torch install (C extensions unloadable) must skip, not error.
    pytest.skip("torch is present but unusable in this environment", allow_module_level=True)

import torch  # noqa: E402
import torch.nn as nn  # noqa: E402

from distributed_ai import (  # noqa: E402
    P2PNetwork, NodeRole, NodeInfo,
    ModelSharder, ModelRegistry, ModelShard,
    InferenceCoordinator, InferenceRequest,
    ShardInferenceEngine, ShardConfig,
    KeyManager, ModelEncryptor, SecureInferenceChannel, EncryptedModelStore,
    TokenEconomy, IncentiveManager, Transaction, TransactionType,
    WebRTCSignalingServer, WebRTCSignal, WebRTCPeer, SignalingMessageType,
    PWAConfig, PWAManager,
    FederatedServer, FederatedLearningManager,
    FederatedConfig, FederatedAlgorithm, AggregationStrategy,
    ClientUpdate, FedAvg, FedProx, SCAFFOLD,
    DistributedAI
)
from distributed_ai.incentives import generate_keypair  # noqa: E402
from distributed_ai.inference import InferenceResult, PipelineParallelModel  # noqa: E402
from distributed_ai.pwa import generate_icon_svg  # noqa: E402

logger = logging.getLogger(__name__)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_dir() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def key_manager(temp_dir: Path) -> KeyManager:
    return KeyManager(str(temp_dir / "keys"))


@pytest.fixture
def fed_config() -> FederatedConfig:
    return FederatedConfig(
        algorithm=FederatedAlgorithm.FEDAVG,
        aggregation=AggregationStrategy.WEIGHTED_AVERAGE,
        num_clients=10,
        clients_per_round=5,
        local_epochs=2,
        num_rounds=5
    )


@pytest.fixture
def mock_network() -> Any:
    network = MagicMock(spec=P2PNetwork)
    network.node_id = "test-node"
    network.peers = {}
    network.send = AsyncMock()
    network.broadcast = AsyncMock()
    network.on = MagicMock()
    return network


@pytest.fixture
def simple_model() -> Any:
    class SimpleModel(nn.Module):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__()
            self.linear = nn.Linear(10, 5)
            self.transformer = nn.Module()
            self.transformer.h = nn.ModuleList([nn.Linear(10, 5), nn.Linear(5, 5)])

        def forward(self, x: Any) -> Any:
            return self.linear(x)
    return SimpleModel()


# ============================================================================
# P2P Network Tests
# ============================================================================

class TestP2PNetwork:
    @pytest.mark.asyncio
    async def test_network_start_stop(self) -> None:
        network = P2PNetwork("test-node", bootstrap_nodes=[])
        await network.start()
        assert network.running
        await network.stop()
        assert not network.running

    def test_message_handler_registration(self) -> None:
        network = P2PNetwork("test-node")
        handler = AsyncMock()
        network.on("test_msg", handler)
        assert "test_msg" in network.message_handlers

    def test_peer_info_creation(self) -> None:
        info = NodeInfo(
            node_id="node1",
            peer_id="peer1",
            role=NodeRole.WORKER,
            address="/ip4/127.0.0.1/tcp/9000",
            models=["model1", "model2"]
        )
        assert info.node_id == "node1"
        assert info.role == NodeRole.WORKER
        assert len(info.models) == 2


# ============================================================================
# Model Sharding Tests
# ============================================================================

class TestModelSharding:
    def test_shard_model_even(self) -> None:
        shards = ModelSharder.shard_model("test-model", 4, {"num_layers": 32})
        assert len(shards) == 4
        assert shards[0].layer_range == (0, 8)
        assert shards[3].layer_range == (24, 32)

    def test_shard_model_uneven(self) -> None:
        shards = ModelSharder.shard_model("test-model", 3, {"num_layers": 10})
        assert len(shards) == 3
        assert shards[0].layer_range == (0, 3)
        assert shards[2].layer_range == (6, 10)

    def test_model_registry_register(self) -> None:
        registry = ModelRegistry()
        shards = [
            ModelShard("model1", 0, 2, (0, 16), 100, "hash1", 512),
            ModelShard("model1", 1, 2, (16, 32), 100, "hash2", 512),
        ]
        registry.register_node_shards("node1", shards)
        
        assert "node1" in registry.node_shards
        assert "model1" in registry.models
        assert len(registry.models["model1"]["shards"]) == 2

    def test_shard_locations(self) -> None:
        registry = ModelRegistry()
        shards1 = [ModelShard("model1", 0, 2, (0, 16), 100, "hash1", 512)]
        shards2 = [ModelShard("model1", 1, 2, (16, 32), 100, "hash2", 512)]
        registry.register_node_shards("node1", shards1)
        registry.register_node_shards("node2", shards2)
        
        locations = registry.get_shard_locations("model1")
        assert 0 in locations
        assert 1 in locations
        assert "node1" in locations[0]
        assert "node2" in locations[1]


# ============================================================================
# Inference Engine Tests
# ============================================================================

class TestInferenceEngine:
    @pytest.mark.asyncio
    async def test_shard_config(self) -> None:
        config = ShardConfig(
            model_id="test-model",
            shard_index=0,
            total_shards=2,
            layer_range=(0, 16),
            device="cpu",
            dtype="float32"
        )
        assert config.model_id == "test-model"
        assert config.shard_index == 0
        assert config.total_shards == 2

    def test_inference_result(self) -> None:
        result = InferenceResult(
            output="test output",
            tokens=10,
            latency_ms=100.0,
            success=True
        )
        assert result.output == "test output"
        assert result.tokens == 10
        assert result.success is True

    def test_pipeline_parallel_model(self, simple_model: Any) -> None:
        pipeline = PipelineParallelModel(simple_model, num_stages=2)
        assert len(pipeline.stages) == 2


# ============================================================================
# Inference Coordinator Tests
# ============================================================================

class TestInferenceCoordinator:
    @pytest.fixture
    def coordinator(self, mock_network: Any) -> InferenceCoordinator:
        registry = ModelRegistry()
        coordinator = InferenceCoordinator(mock_network, registry, "test-node")
        return coordinator

    @pytest.mark.asyncio
    async def test_coordinate_inference_no_model(self, coordinator: Any) -> None:
        request = InferenceRequest(
            request_id="test-1",
            model_id="nonexistent",
            prompt="Hello",
            params={},
            requester_id="test-node",
            timestamp=0
        )
        
        response = await coordinator.coordinate_inference(request)
        assert not response.success
        assert "No free backend available" in response.error

    @pytest.mark.asyncio
    async def test_coordinate_inference_success(self, coordinator: Any, mock_network: Any) -> None:
        # Setup registry with model
        from distributed_ai import ModelShard
        shards = [
            ModelShard("model1", 0, 2, (0, 16), 100, "hash1", 512),
            ModelShard("model1", 1, 2, (16, 32), 100, "hash2", 512),
        ]
        coordinator.registry.register_node_shards("worker1", shards[:1])
        coordinator.registry.register_node_shards("worker2", shards[1:])

        # Mock network send
        async def mock_send(peer_id: Any, msg_type: Any, payload: Any) -> None:
            if msg_type == "inference_request":
                coordinator.pending_requests[payload["request_id"]].set_result({
                    "success": True,
                    "output": f"[Shard {payload['shard_index']}] {payload['input']}",
                    "tokens": 5
                })
        mock_network.send = mock_send

        request = InferenceRequest(
            request_id="test-1",
            model_id="model1",
            prompt="Hello world",
            params={},
            requester_id="test-node",
            timestamp=0
        )

        response = await coordinator.coordinate_inference(request)
        assert response.success
        assert "Shard 0" in response.text
        assert "Shard 1" in response.text
        assert len(response.nodes_involved) == 2


# ============================================================================
# Encryption Tests
# ============================================================================

class TestEncryption:

    def test_generate_symmetric_key(self, key_manager: Any) -> None:
        key = key_manager.generate_symmetric_key("test-key")
        assert key.algorithm == "AES-256-GCM"
        assert key.private_key is not None
        assert len(key.private_key) == 32

    def test_generate_x25519_keypair(self, key_manager: Any) -> None:
        key = key_manager.generate_x25519_keypair("test-x25519")
        assert key.algorithm == "X25519"
        assert key.private_key is not None
        assert key.public_key is not None
        assert len(key.private_key) == 32
        assert len(key.public_key) == 32

    def test_encrypt_decrypt_model(self, key_manager: Any, temp_dir: Any) -> None:
        encryptor = ModelEncryptor(key_manager)
        key = key_manager.generate_symmetric_key("test-model-key")
        
        weights = {"layer1.weight": torch.randn(10, 10), "layer1.bias": torch.randn(10)}
        
        encrypted = encryptor.encrypt_model_weights(weights, key.key_id)
        decrypted = encryptor.decrypt_model_weights(encrypted)
        
        assert torch.allclose(weights["layer1.weight"], decrypted["layer1.weight"])
        assert torch.allclose(weights["layer1.bias"], decrypted["layer1.bias"])

    def test_secure_channel(self, key_manager: Any) -> None:
        key_manager.generate_x25519_keypair("local-key")
        channel = SecureInferenceChannel(key_manager, "local-key")
        
        # Add peer
        peer_key = key_manager.generate_x25519_keypair("peer-key")
        channel.add_peer("peer1", peer_key.public_key)
        
        # Encrypt and decrypt
        data = b"Hello, secure world!"
        encrypted = channel.encrypt_for_peer("peer1", data)
        decrypted = channel.decrypt_from_peer("peer1", encrypted)
        
        assert decrypted == data

    def test_encrypted_model_store(self, key_manager: Any, temp_dir: Any) -> None:
        store = EncryptedModelStore(key_manager, str(temp_dir / "encrypted_models"))
        key = key_manager.generate_symmetric_key("model-key")
        
        weights = {"layer1.weight": torch.randn(5, 5)}
        store.store_model("test-model", weights, key.key_id)
        
        loaded = store.load_model("test-model")
        assert torch.allclose(weights["layer1.weight"], loaded["layer1.weight"])


# ============================================================================
# Token Economy Tests
# ============================================================================

class TestTokenEconomy:
    @pytest.fixture
    def economy(self) -> TokenEconomy:
        return TokenEconomy(initial_supply=1_000_000)

    def test_create_account(self, economy: Any) -> None:
        private_key, public_key = generate_keypair()
        address = economy.create_account(public_key)
        assert address.startswith("ai")
        assert economy.get_balance(address) == 0

    def test_transfer(self, economy: Any) -> None:
        private_key1, public_key1 = generate_keypair()
        private_key2, public_key2 = generate_keypair()
        
        addr1 = economy.create_account(public_key1)
        addr2 = economy.create_account(public_key2)
        
        # Fund first account from genesis
        economy.accounts[addr1].balance = 1000
        
        tx = economy.transfer(addr1, addr2, 100, fee=10)
        assert tx.amount == 100
        assert tx.fee == 10
        assert economy.get_balance(addr1) == 890  # 1000 - 100 - 10
        assert economy.get_balance(addr2) == 100

    def test_stake_unstake(self, economy: Any) -> None:
        private_key, public_key = generate_keypair()
        address = economy.create_account(public_key)
        economy.accounts[address].balance = 10_000_000
        
        # Stake
        economy.stake(address, 5_000_000)
        assert economy.get_stake(address) == 5_000_000
        assert economy.get_balance(address) == 5_000_000
        assert address in economy.validators
        
        # Unstake
        economy.unstake(address, 2_000_000)
        assert economy.get_stake(address) == 3_000_000
        assert economy.get_balance(address) == 7_000_000

    def test_compute_reward(self, economy: Any) -> None:
        private_key, public_key = generate_keypair()
        address = economy.create_account(public_key)
        
        tx = economy.reward_compute(address, 10, "model1")
        assert tx.amount > 0
        assert economy.get_balance(address) > 0
        assert economy.compute_rewards[address] > 0

    def test_block_creation(self, economy: Any) -> None:
        # Create validator
        private_key, public_key = generate_keypair()
        address = economy.create_account(public_key)
        economy.accounts[address].balance = 10_000_000
        economy.stake(address, 5_000_000)
        
        # Create transactions
        txs = [
            Transaction(
                tx_id="tx1",
                tx_type=TransactionType.TRANSFER,
                from_address=economy.genesis_address,
                to_address=address,
                amount=100,
                fee=0,
                nonce=0,
                timestamp=time.time()
            )
        ]
        
        block = economy.create_block(txs)
        assert block.height == 1
        assert block.validator == address
        assert block.merkle_root != ""


# ============================================================================
# Incentive Manager Tests
# ============================================================================

class TestIncentiveManager:
    @pytest.fixture
    def incentive_manager(self, mock_network: Any) -> IncentiveManager:
        economy = TokenEconomy()
        return IncentiveManager(economy, mock_network)

    def test_initialize_node(self, incentive_manager: Any) -> None:
        private_key, public_key = generate_keypair()
        incentive_manager.initialize_node(private_key)
        
        assert incentive_manager.node_address is not None
        assert incentive_manager.node_address.startswith("ai")

    def test_record_compute(self, incentive_manager: Any) -> None:
        private_key, public_key = generate_keypair()
        incentive_manager.initialize_node(private_key)
        
        incentive_manager.record_compute("model1", 10)
        assert incentive_manager.token_economy.compute_rewards[incentive_manager.node_address] > 0


# ============================================================================
# WebRTC Tests
# ============================================================================

class TestWebRTC:
    def test_signaling_message_types(self) -> None:
        assert SignalingMessageType.OFFER.value == "offer"
        assert SignalingMessageType.ANSWER.value == "answer"
        assert SignalingMessageType.ICE_CANDIDATE.value == "ice_candidate"

    def test_signaling_message_creation(self) -> None:
        signal = WebRTCSignal(
            type=SignalingMessageType.OFFER,
            from_peer="peer1",
            to_peer="peer2",
            payload={"sdp": "test"}
        )
        assert signal.type == SignalingMessageType.OFFER
        assert signal.from_peer == "peer1"
        assert signal.to_peer == "peer2"

    def test_peer_creation(self) -> None:
        peer = WebRTCPeer(
            peer_id="peer1",
            role="worker",
            capabilities={"gpu": True, "models": ["model1"]}
        )
        assert peer.peer_id == "peer1"
        assert peer.role == "worker"
        assert peer.capabilities["gpu"] is True


# ============================================================================
# WebRTC Signaling Server Tests
# ============================================================================

class TestWebRTCSignalingServer:
    @pytest.fixture
    def server(self) -> WebRTCSignalingServer:
        return WebRTCSignalingServer("0.0.0.0", 8084)

    @pytest.mark.asyncio
    async def test_server_start_stop(self, server: Any) -> None:
        await server.start()
        assert server.running
        await server.stop()
        assert not server.running

    def test_message_handler_registration(self, server: Any) -> None:
        handler = AsyncMock()
        server.on("test_msg", handler)
        assert "test_msg" in server.message_handlers


# ============================================================================
# PWA Tests
# ============================================================================

class TestPWA:
    def test_pwa_config(self) -> None:
        config = PWAConfig(
            name="Test App",
            short_name="TestApp",
            theme_color="#ff0000"
        )
        assert config.name == "Test App"
        assert config.theme_color == "#ff0000"

    def test_manifest_generation(self) -> None:
        config = PWAConfig(name="Test")
        manager = PWAManager(config)
        manifest = json.loads(manager.generate_manifest())
        
        assert manifest["name"] == "Test"
        assert "icons" in manifest
        assert len(manifest["icons"]) > 0

    def test_service_worker_generation(self) -> None:
        config = PWAConfig()
        manager = PWAManager(config)
        sw = manager.generate_service_worker()
        
        assert "CACHE_NAME" in sw
        assert "install" in sw
        assert "fetch" in sw

    def test_offline_page(self) -> None:
        config = PWAConfig()
        manager = PWAManager(config)
        offline = manager.generate_offline_page()
        
        assert "You're Offline" in offline
        assert "retry" in offline.lower()

    def test_icon_generation(self) -> None:
        svg = generate_icon_svg(192)
        assert "<svg" in svg
        assert "viewBox" in svg


# ============================================================================
# Federated Learning Tests
# ============================================================================

class TestFederatedLearning:

    @pytest.fixture
    def fed_server(self, fed_config: Any, simple_model: Any) -> FederatedServer:
        return FederatedServer(simple_model, fed_config)

    def test_fed_config(self, fed_config: Any) -> None:
        assert fed_config.algorithm == FederatedAlgorithm.FEDAVG
        assert fed_config.clients_per_round == 5
        assert fed_config.local_epochs == 2

    def test_shard_model_even(self) -> None:
        shards = ModelSharder.shard_model("test-model", 4, {"num_layers": 32})
        assert len(shards) == 4
        assert shards[0].layer_range == (0, 8)
        assert shards[3].layer_range == (24, 32)

    def test_model_registry(self, fed_server: Any) -> None:
        from distributed_ai import ModelShard
        shards = [
            ModelShard("model1", 0, 2, (0, 16), 100, "hash1", 512),
            ModelShard("model1", 1, 2, (16, 32), 100, "hash2", 512),
        ]
        registry = ModelRegistry()
        registry.register_node_shards("worker1", shards[:1])
        registry.register_node_shards("worker2", shards[1:])

        locations = registry.get_shard_locations("model1")
        assert len(locations) == 2

    def test_select_clients(self, fed_server: Any) -> None:
        for i in range(10):
            fed_server.register_client(f"client{i}", {"samples": 100})
        
        selected = fed_server.select_clients(5)
        assert len(selected) == 5
        assert all(c in fed_server.client_registry for c in selected)

    @pytest.mark.asyncio
    async def test_fedavg_aggregation(self, fed_config: Any) -> None:
        from distributed_ai import ClientUpdate
        
        updates = [
            ClientUpdate(
                client_id="client1",
                round_num=1,
                model_delta={"layer1.weight": torch.tensor([1.0, 2.0])},
                num_samples=100,
                loss=0.5,
                accuracy=0.8,
                training_time=10.0,
                timestamp=time.time()
            ),
            ClientUpdate(
                client_id="client2",
                round_num=1,
                model_delta={"layer1.weight": torch.tensor([3.0, 4.0])},
                num_samples=100,
                loss=0.4,
                accuracy=0.9,
                training_time=10.0,
                timestamp=time.time()
            )
        ]
        
        class _LayerModel(nn.Module):  # type: ignore[misc]
            def __init__(self) -> None:
                super().__init__()
                self.layer1 = nn.Linear(2, 2, bias=False)
                with torch.no_grad():
                    self.layer1.weight.zero_()

        local_server = FederatedServer(_LayerModel(), fed_config)
        result = await local_server._weighted_average_aggregation(updates)
        
        # Weighted average: (1*100 + 3*100)/200 = 2, (2*100 + 4*100)/200 = 3
        expected = torch.tensor([2.0, 3.0])
        assert torch.allclose(result["layer1.weight"], expected)

    def test_fedavg_class(self) -> None:
        updates = [
            ClientUpdate("c1", 1, {"w": torch.tensor([1.0])}, 100, 0.5, 0.8, 10, 0),
            ClientUpdate("c2", 1, {"w": torch.tensor([3.0])}, 100, 0.4, 0.9, 10, 0),
        ]
        global_weights = {"w": torch.tensor([0.0])}
        result = FedAvg.aggregate(updates, global_weights)
        assert torch.allclose(result["w"], torch.tensor([2.0]))

    def test_fedprox_proximal_term(self) -> None:
        local = {"w": torch.tensor([2.0])}
        global_w = {"w": torch.tensor([1.0])}
        proximal = FedProx.proximal_term(local, global_w, 0.01)
        # (2-1)^2 * 0.01/2 = 0.005
        assert abs(proximal - 0.005) < 1e-6

    def test_scaffold_control_variates(self) -> None:
        scaffold = SCAFFOLD()
        updates = [
            ClientUpdate("c1", 1, {"w": torch.tensor([1.0])}, 100, 0.5, 0.8, 10, 0),
        ]
        scaffold.update_server_control(updates, 0.1)
        assert "w" in scaffold.server_control_variates


# ============================================================================
# Full Stack Integration Tests
# ============================================================================

class TestFullStackIntegration:
    @pytest.mark.asyncio
    async def test_distributed_ai_node_lifecycle(self) -> None:
        with patch("distributed_ai.node.P2PNetwork.start", new_callable=AsyncMock), \
             patch("distributed_ai.node.WebUI.start", new_callable=AsyncMock):
            
            node = DistributedAI(node_id="test-node", role=NodeRole.WORKER)
            await node.start()
            assert node.running
            await node.stop()
            assert not node.running

    @pytest.mark.asyncio
    async def test_full_inference_pipeline(self, mock_network: Any) -> None:
        """Test complete inference pipeline from request to response"""
        # Setup
        registry = ModelRegistry()
        from distributed_ai import ModelShard
        shards = [ModelShard("model1", 0, 1, (0, 32), 100, "hash1", 512)]
        registry.register_node_shards("worker1", shards)
        
        coordinator = InferenceCoordinator(mock_network, registry, "coordinator")
        
        # Mock worker response
        async def mock_send(peer_id: Any, msg_type: Any, payload: Any) -> None:
            if msg_type == "inference_request":
                coordinator.pending_requests[payload["request_id"]].set_result({
                    "success": True,
                    "output": "Hello world",
                    "tokens": 2
                })
        
        mock_network.send = mock_send
        
        # Run inference
        coordinator = InferenceCoordinator(mock_network, registry, "coordinator")
        request = InferenceRequest(
            request_id="test-1",
            model_id="model1",
            prompt="Hello",
            params={},
            requester_id="user1",
            timestamp=time.time()
        )
        
        response = await coordinator.coordinate_inference(request)
        
        assert response.success
        assert response.text == "Hello world"
        assert response.tokens_generated == 2

    @pytest.mark.asyncio
    async def test_encryption_inference_pipeline(self, temp_dir: Any) -> None:
        """Test encrypted model storage -> load -> inference"""
        key_manager = KeyManager(str(temp_dir / "keys"))
        store = EncryptedModelStore(key_manager, str(temp_dir / "models"))
        
        # Store encrypted model
        key = key_manager.generate_symmetric_key("model-key")
        weights = {"layer1.weight": torch.randn(5, 5)}
        store.store_model("test-model", weights, key.key_id)
        
        # Load and verify
        loaded = store.load_model("test-model")
        assert torch.allclose(weights["layer1.weight"], loaded["layer1.weight"])

    @pytest.mark.asyncio
    async def test_token_economy_inference_rewards(self, mock_network: Any) -> None:
        economy = TokenEconomy()
        incentive = IncentiveManager(economy, mock_network)
        
        private_key, public_key = generate_keypair()
        incentive.initialize_node(private_key)
        
        # Record compute
        incentive.record_compute("model1", 10)
        
        balance = incentive.get_balance()
        assert balance > 0
        assert economy.compute_rewards[incentive.node_address] > 0

    @pytest.mark.asyncio
    async def test_federated_learning_integration(self, simple_model: Any, fed_config: Any) -> None:
        """Test federated learning coordinator + client"""
        manager = FederatedLearningManager(None, simple_model, fed_config)
        manager.set_as_coordinator(simple_model)
        
        # Register mock clients
        for i in range(5):
            manager.server.register_client(f"client{i}", {"samples": 100})
        
        # Run one round (mocked)
        with patch.object(manager.server, '_send_training_task', new_callable=AsyncMock) as mock_task:
            mock_task.return_value = ClientUpdate(
                client_id="client0",
                round_num=1,
                model_delta={"layer1.weight": torch.tensor([0.1])},
                num_samples=100,
                loss=0.5,
                accuracy=0.8,
                training_time=10.0,
                timestamp=time.time()
            )
            
            round_result = await manager.server.start_round()
            
            assert round_result.round_num == 1
            assert len(round_result.participating_clients) > 0


# ============================================================================
# Performance/Benchmark Tests
# ============================================================================

class TestPerformance:
    @pytest.mark.asyncio
    async def test_model_loading_time(self, simple_model: Any, temp_dir: Any) -> None:
        """Benchmark model loading"""
        engine = ShardInferenceEngine(ShardConfig(
            model_id="test",
            shard_index=0,
            total_shards=1,
            layer_range=(0, 1)
        ))
        # Just test instantiation, not actual load (requires model files)
        assert engine.config.model_id == "test"

    def test_encryption_performance(self, key_manager: Any, temp_dir: Any) -> None:
        """Benchmark encryption/decryption"""
        import time
        
        encryptor = ModelEncryptor(key_manager)
        key = key_manager.generate_symmetric_key("perf-key")
        
        # Large weights
        weights = {f"layer{i}.weight": torch.randn(100, 100) for i in range(10)}
        
        start = time.time()
        encrypted = encryptor.encrypt_model_weights(weights, key.key_id)
        encrypt_time = time.time() - start
        
        start = time.time()
        encryptor.decrypt_model_weights(encrypted)
        decrypt_time = time.time() - start
        
        # Should complete in reasonable time
        assert encrypt_time < 1.0
        assert decrypt_time < 1.0


# ============================================================================
# CLI/Entry Point Tests
# ============================================================================

class TestCLI:
    def test_version_output(self) -> None:
        import distributed_ai.main as _main_module
        _ = _main_module  # verifies distributed_ai.main imports cleanly
        from distributed_ai import __version__
        assert __version__ == "0.1.0"

    def test_argparse_parsing(self) -> None:
        from distributed_ai.node import main as _node_main
        _ = _node_main  # verifies distributed_ai.node imports cleanly
        import argparse
        
        parser = argparse.ArgumentParser()
        parser.add_argument("--role", choices=["worker", "coordinator", "bootstrap"])
        parser.add_argument("--web-port", type=int)
        
        args = parser.parse_args(["--role", "worker", "--web-port", "8080"])
        assert args.role == "worker"
        assert args.web_port == 8080


# ============================================================================
# Run Tests
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
