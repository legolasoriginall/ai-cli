"""Tests for distributed_ai.coordinator module."""
from typing import Any

import pytest


class TestCoordinatorLazyImport:
    def test_import_without_torch_transformers(self) -> None:
        import distributed_ai.coordinator as coord
        assert hasattr(coord, "InferenceCoordinator")


class TestInferenceCoordinator:
    def _make_coordinator(self) -> Any:
        from distributed_ai.network import P2PNetwork
        from distributed_ai.sharding import ModelRegistry
        from distributed_ai.coordinator import InferenceCoordinator

        network = P2PNetwork(node_id="test-node")
        registry = ModelRegistry.__new__(ModelRegistry)
        coordinator = InferenceCoordinator(network, registry, "test-node")
        return coordinator

    def test_fallback_candidates(self) -> None:
        coordinator = self._make_coordinator()

        # Test explicit provider - the function keeps full model string
        candidates = coordinator._fallback_candidates("ollama/qwen2.5:1.5b")
        assert candidates[0] == ("ollama", "ollama/qwen2.5:1.5b")

        # Test explicit lmstudio
        candidates = coordinator._fallback_candidates("lmstudio/qwen2.5-1.5b-instruct")
        assert candidates[0] == ("lmstudio", "lmstudio/qwen2.5-1.5b-instruct")

        # Test explicit opencode
        candidates = coordinator._fallback_candidates("opencode/big-pickle")
        assert candidates[0] == ("opencode", "opencode/big-pickle")

        # Test no explicit provider
        candidates = coordinator._fallback_candidates("some-model")
        assert ("ollama", "some-model") in candidates
        assert ("lmstudio", "some-model") in candidates
        assert ("opencode", "some-model") in candidates

        # Test auto/default - "auto" is treated as a model name, not special
        candidates = coordinator._fallback_candidates("auto")
        assert ("ollama", "auto") in candidates
        assert ("lmstudio", "auto") in candidates
        assert ("opencode", "auto") in candidates

        # Test free/default - empty string triggers defaults
        candidates = coordinator._fallback_candidates("")
        assert ("ollama", "qwen2.5:0.5b") in candidates
        assert ("lmstudio", "qwen2.5-1.5b-instruct") in candidates
        assert ("opencode", "opencode/big-pickle") in candidates

    def test_build_pipeline(self) -> None:
        coordinator = self._make_coordinator()

        # Mock locations
        locations: dict[int, list[str]] = {
            0: ["node1", "node2"],
            1: ["node2", "node3"],
            2: ["node3"],
        }

        # Mock find_best_node_for_shard
        def mock_find_best(model_id: str, shard_idx: int) -> str:
            return locations[shard_idx][0]

        coordinator.registry.find_best_node_for_shard = mock_find_best

        from distributed_ai.inference import InferenceRequest
        request = InferenceRequest(
            request_id="test-123",
            model_id="test-model",
            prompt="Hello",
        )

        pipeline = coordinator._build_pipeline(request, locations)
        assert len(pipeline) == 3
        assert pipeline[0]["shard_index"] == 0
        assert pipeline[0]["is_first"] is True
        assert pipeline[0]["is_last"] is False
        assert pipeline[1]["shard_index"] == 1
        assert pipeline[1]["is_first"] is False
        assert pipeline[1]["is_last"] is False
        assert pipeline[2]["shard_index"] == 2
        assert pipeline[2]["is_first"] is False
        assert pipeline[2]["is_last"] is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
