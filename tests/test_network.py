from distributed_ai.network import NodeRole, NodeInfo, P2PNetwork


class TestNetwork:
    def test_node_role_enum(self) -> None:
        assert NodeRole.WORKER.value == "worker"
        assert NodeRole.COORDINATOR.value == "coordinator"
        assert NodeRole.CLIENT.value == "client"
        assert NodeRole.BOOTSTRAP.value == "bootstrap"

    def test_node_info_creation(self) -> None:
        info = NodeInfo(
            node_id="n1",
            peer_id="peer1",
            role=NodeRole.WORKER,
            address="/ip4/127.0.0.1/tcp/4001"
        )
        assert info.node_id == "n1"
        assert info.peer_id == "peer1"
        assert info.role == NodeRole.WORKER
        assert info.address == "/ip4/127.0.0.1/tcp/4001"

    def test_p2p_network_creation(self) -> None:
        network = P2PNetwork(node_id="test_node")
        assert network.node_id == "test_node"
        assert network.listen_addr == "/ip4/0.0.0.0/tcp/0"
        assert network.running is False
