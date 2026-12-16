"""Tests for distributed_ai.federated module."""
import asyncio
from dataclasses import asdict
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest


class TestFederatedConfig:
    def test_defaults(self) -> None:
        from distributed_ai.federated import FederatedConfig

        cfg = FederatedConfig()
        assert cfg.num_clients == 10
        assert cfg.clients_per_round == 5
        assert cfg.local_epochs == 5
        assert cfg.batch_size == 32
        assert cfg.learning_rate == 0.01
        assert cfg.secure_aggregation is True
        assert cfg.differential_privacy is False

    def test_custom_values(self) -> None:
        from distributed_ai.federated import FederatedConfig

        cfg = FederatedConfig(num_clients=100, clients_per_round=10, local_epochs=3)
        assert cfg.num_clients == 100
        assert cfg.clients_per_round == 10
        assert cfg.local_epochs == 3

    def test_asdict_roundtrip(self) -> None:
        from distributed_ai.federated import FederatedConfig

        cfg = FederatedConfig(num_clients=7)
        data = asdict(cfg)
        assert isinstance(data, dict)
        assert data["num_clients"] == 7


class TestAggregationStrategy:
    def test_values(self) -> None:
        from distributed_ai.federated import AggregationStrategy

        assert AggregationStrategy.WEIGHTED_AVERAGE.value == "weighted_average"
        assert AggregationStrategy.UNIFORM_AVERAGE.value == "uniform_average"
        assert AggregationStrategy.SECURE_AGG.value == "secure_aggregation"
        assert AggregationStrategy.MEDIAN.value == "median"
        assert AggregationStrategy.TRIMMED_MEAN.value == "trimmed_mean"


class TestFederatedAlgorithm:
    def test_values(self) -> None:
        from distributed_ai.federated import FederatedAlgorithm

        assert FederatedAlgorithm.FEDAVG.value == "fedavg"
        assert FederatedAlgorithm.FEDPROX.value == "fedprox"
        assert FederatedAlgorithm.FEDOPT.value == "fedopt"


class TestClientUpdate:
    def test_create(self) -> None:
        from distributed_ai.federated import ClientUpdate

        update = ClientUpdate(
            client_id="client-1",
            round_num=1,
            model_delta={"w1": 0.1, "w2": -0.2},  # type: ignore[dict-item]
            num_samples=100,
            loss=0.5,
            accuracy=0.8,
            training_time=10.0,
            timestamp=1234567890.0,
        )
        assert update.client_id == "client-1"
        assert update.round_num == 1
        assert update.model_delta == {"w1": 0.1, "w2": -0.2}
        assert update.num_samples == 100


class TestFederatedRound:
    def test_create(self) -> None:
        from distributed_ai.federated import FederatedRound

        rnd = FederatedRound(
            round_num=3,
            participating_clients=["c1", "c2"],
            aggregated_weights={"w1": 0.5},  # type: ignore[dict-item]
            global_loss=0.4,
            global_accuracy=0.9,
            client_updates=[],
            round_time=2.5,
            timestamp=1234567890.0,
        )
        assert rnd.round_num == 3
        assert rnd.participating_clients == ["c1", "c2"]
        assert rnd.aggregated_weights == {"w1": 0.5}


class TestWeightedAverageAggregation:
    def test_aggregate_runs_without_error(self) -> None:
        from distributed_ai.federated import FederatedServer, ClientUpdate, FederatedConfig

        mock_torch = MagicMock()
        mock_tensor1 = MagicMock()
        mock_tensor2 = MagicMock()
        mock_zeros = MagicMock(return_value=mock_tensor1)

        mock_torch.zeros_like = mock_zeros
        mock_tensor1.__mul__.return_value = mock_tensor2
        mock_tensor1.__iadd__.return_value = mock_tensor1

        updates = [
            ClientUpdate(
                client_id="c1", round_num=1, model_delta={"w1": mock_tensor2},
                num_samples=10, loss=0.5, accuracy=0.8, training_time=1.0, timestamp=1.0,
            ),
        ]

        server = FederatedServer.__new__(FederatedServer)
        server.config = FederatedConfig()  # default WEIGHTED_AVERAGE
        server.device = "cpu"  # type: ignore[assignment]
        server.global_model = MagicMock()
        server.global_model.named_parameters.return_value = []

        async def run() -> dict[str, Any]:
            with patch("distributed_ai.federated.torch", mock_torch):
                return await server._aggregate_updates(updates, round_num=1)

        result = asyncio.run(run())
        assert isinstance(result, dict)
        assert mock_zeros.call_count >= 1


class TestEmptyAggregation:
    def test_empty_returns_global_weights(self) -> None:
        from distributed_ai.federated import FederatedServer

        mock_torch = MagicMock()
        mock_model = MagicMock()
        mock_model.named_parameters.return_value = []

        server = FederatedServer.__new__(FederatedServer)
        server.global_model = mock_model
        server.device = "cpu"  # type: ignore[assignment]

        async def run() -> dict[str, Any]:
            with patch("distributed_ai.federated.torch", mock_torch):
                return await server._aggregate_updates([], round_num=1)

        result = asyncio.run(run())
        assert result == {}


class TestLazyImportWithoutTorch:
    def test_import_without_torch(self) -> None:
        """Module must import cleanly even when torch is not installed."""
        import distributed_ai.federated as fed

        assert fed.HAS_TORCH is False
        fed_any = cast(Any, fed)
        assert fed_any.torch is None
        assert fed_any.nn is None
        assert fed_any.F is None
        assert fed_any.DataLoader is None

    def test_lazy_import_from_package(self) -> None:
        from distributed_ai import FederatedConfig, FedAvg, AggregationStrategy

        assert FederatedConfig is not None
        assert FedAvg is not None
        assert AggregationStrategy is not None


if __name__ == "__main__":
    import sys

    sys.exit(pytest.main([__file__, "-v"]))
