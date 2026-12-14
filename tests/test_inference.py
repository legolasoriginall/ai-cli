"""Tests for distributed_ai.inference module."""
import pytest


class TestInferenceLazyImport:
    def test_import_without_torch_transformers(self) -> None:
        import distributed_ai.inference as inf
        assert hasattr(inf, "InferenceRequest")
        assert hasattr(inf, "InferenceResponse")
        assert hasattr(inf, "ShardConfig")
        assert hasattr(inf, "ShardInferenceEngine")
        assert hasattr(inf, "HAS_TORCH")
        assert hasattr(inf, "HAS_TRANSFORMERS")

    def test_has_torch_false_when_not_installed(self) -> None:
        import distributed_ai.inference as inf
        assert inf.HAS_TORCH is False

    def test_has_transformers_false_when_not_installed(self) -> None:
        import distributed_ai.inference as inf
        assert inf.HAS_TRANSFORMERS is False


class TestInferenceDataClasses:
    def test_inference_request_creation(self) -> None:
        from distributed_ai.inference import InferenceRequest
        req = InferenceRequest(
            request_id="test-123",
            model_id="test-model",
            prompt="Hello world",
            max_tokens=100,
        )
        assert req.request_id == "test-123"
        assert req.model_id == "test-model"
        assert req.prompt == "Hello world"
        assert req.max_tokens == 100
        assert req.temperature == 0.7
        assert req.top_p == 0.9
        assert req.stream is False

    def test_inference_response_creation(self) -> None:
        from distributed_ai.inference import InferenceResponse
        resp = InferenceResponse(
            request_id="test-123",
            model_id="test-model",
            text="Hello",
            tokens_generated=5,
            latency_ms=100.0,
            success=True,
        )
        assert resp.request_id == "test-123"
        assert resp.text == "Hello"
        assert resp.tokens_generated == 5
        assert resp.latency_ms == 100.0
        assert resp.success is True
        assert resp.error is None

    def test_shard_config_creation(self) -> None:
        from distributed_ai.inference import ShardConfig
        config = ShardConfig(
            model_id="test-model",
            shard_index=0,
            total_shards=2,
            layer_range=(0, 12),
            device="cpu",
            dtype="float32",
        )
        assert config.model_id == "test-model"
        assert config.shard_index == 0
        assert config.total_shards == 2
        assert config.layer_range == (0, 12)
        assert config.device == "cpu"
        assert config.dtype == "float32"

    def test_inference_result_creation(self) -> None:
        from distributed_ai.inference import InferenceResult
        result = InferenceResult(
            output="test output",
            tokens=10,
            latency_ms=50.0,
            success=True,
        )
        assert result.output == "test output"
        assert result.tokens == 10
        assert result.latency_ms == 50.0
        assert result.success is True
        assert result.error is None


class TestShardInferenceEngine:
    def test_engine_creation(self) -> None:
        from distributed_ai.inference import ShardInferenceEngine, ShardConfig
        config = ShardConfig(
            model_id="test-model",
            shard_index=0,
            total_shards=2,
            layer_range=(0, 12),
        )
        engine = ShardInferenceEngine(config)
        assert engine.config == config
        assert engine.loaded is False
        assert engine.model is None
        assert engine.tokenizer is None

    def test_resolve_device_and_dtype_without_torch(self) -> None:
        from distributed_ai.inference import ShardInferenceEngine, ShardConfig
        config = ShardConfig(
            model_id="test-model",
            shard_index=0,
            total_shards=2,
            layer_range=(0, 12),
            device="auto",
            dtype="float16",
        )
        engine = ShardInferenceEngine(config)
        # Should not crash even without torch - uses cast
        device, dtype = engine._resolve_device_and_dtype()
        assert device in ("cuda", "cpu")
        assert dtype is not None


class TestModelManager:
    def test_model_manager_creation(self) -> None:
        from distributed_ai.inference import ModelManager
        manager = ModelManager()
        assert hasattr(manager, "engines")
        assert isinstance(manager.engines, dict)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
