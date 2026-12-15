"""Tests for distributed_ai.sdk (config, event system, sync wrapper, lazy imports)."""

import asyncio
import importlib.util
from collections.abc import Coroutine
from typing import Any, TypeVar

import pytest

from distributed_ai.sdk import (
    DistributedAIClient,
    DistributedAIConfig,
    DistributedAISyncClient,
    InferenceOptions,
    InferenceResult,
    ModelInfo,
    create_client,
    create_sync_client,
)

HAS_DEPS = (
    importlib.util.find_spec("aiohttp") is not None
    and importlib.util.find_spec("websockets") is not None
)

_T = TypeVar("_T")


def _run(coro: Coroutine[Any, Any, _T]) -> _T:
    return asyncio.run(coro)


class TestConfigAndFactories:
    def test_config_defaults_and_kwargs(self) -> None:
        config = DistributedAIConfig()
        assert config.default_model == "qwen2.5:1.5b"
        assert config.signaling_server == "ws://localhost:8084"
        custom = DistributedAIConfig(default_model="llama3", max_tokens=99)
        assert custom.default_model == "llama3"
        assert custom.max_tokens == 99

    def test_client_accepts_config_and_kwargs(self) -> None:
        client = DistributedAIClient(DistributedAIConfig(default_model="m1"))
        assert client.config.default_model == "m1"
        client2 = DistributedAIClient(default_model="m2")
        assert client2.config.default_model == "m2"

    def test_factories(self) -> None:
        client = create_client(bootstrap_nodes=["ws://a:1"], model="mx")
        assert isinstance(client, DistributedAIClient)
        assert client.config.bootstrap_nodes == ["ws://a:1"]
        assert client.config.default_model == "mx"
        sync_client = create_sync_client(model="my")
        assert isinstance(sync_client, DistributedAISyncClient)
        assert sync_client._async_client.config.default_model == "my"

    def test_dataclasses(self) -> None:
        result = InferenceResult(text="hi", tokens=3, latency_ms=1.5, model="m", provider="p")
        assert result.finish_reason == "stop"
        assert result.usage == {}
        info = ModelInfo(
            model_id="m1", name="M", description="d", parameter_count=7_000_000_000,
            size_mb=4000.0, category="llm", tags=["t"], price_per_inference=5,
            rating=4.5, downloads=10, verified=True, sharded=False, shard_count=1,
        )
        assert info.model_id == "m1"
        options = InferenceOptions(model="m", temperature=0.2)
        assert options.stop_sequences == []


class TestEventSystem:
    def test_on_off_and_emit_sync_handler(self) -> None:
        client = DistributedAIClient()
        seen: list[Any] = []
        client.on("connected", seen.append)
        client._emit("connected", {"node_id": "n1"})
        assert seen == [{"node_id": "n1"}]
        client.off("connected")
        client._emit("connected", {"node_id": "n2"})
        assert seen == [{"node_id": "n1"}]

    def test_off_specific_handler(self) -> None:
        client = DistributedAIClient()
        seen_a: list[Any] = []
        seen_b: list[Any] = []
        client.on("evt", seen_a.append)
        client.on("evt", seen_b.append)
        client.off("evt", seen_a.append)
        client._emit("evt", 1)
        assert seen_a == []
        assert seen_b == [1]

    def test_emit_async_handler(self) -> None:
        client = DistributedAIClient()
        seen: list[Any] = []

        async def handler(data: Any) -> None:
            seen.append(data)

        async def scenario() -> None:
            client.on("evt", handler)
            client._emit("evt", "payload")
            await asyncio.sleep(0)

        _run(scenario())
        assert seen == ["payload"]

    def test_handler_exception_is_swallowed(self) -> None:
        client = DistributedAIClient()

        def boom(data: Any) -> None:
            raise RuntimeError("handler failed")

        client.on("evt", boom)
        client._emit("evt", {})  # must not raise


class TestClientState:
    def test_initial_state(self) -> None:
        client = DistributedAIClient()
        assert client.is_connected is False
        assert client.node_id is None
        assert client.is_validator() is False

    def test_health_check_and_stats(self) -> None:
        client = DistributedAIClient()
        health = _run(client.health_check())
        assert health["connected"] is False
        assert health["ws_connected"] is False
        assert health["session_open"] is False
        stats = _run(client.get_network_stats())
        assert stats["connected"] is False
        assert stats["peers"] == 0

    def test_placeholder_methods(self) -> None:
        client = DistributedAIClient()
        assert _run(client.get_balance()) == 0
        assert _run(client.get_stake()) == 0
        assert _run(client.stake_tokens(100)) == ""
        assert _run(client.unstake_tokens(100)) == ""
        payload = b"raw-bytes"
        assert client.encrypt_data(payload, "k1") is payload
        assert client.decrypt_data(payload, "k1") is payload

    def test_disconnect_when_not_connected_is_noop(self) -> None:
        client = DistributedAIClient()
        _run(client.disconnect())  # must not raise


class TestLazyImports:
    def test_connect_requires_deps_when_missing(self) -> None:
        import distributed_ai.sdk as sdk

        if HAS_DEPS and getattr(sdk, "aiohttp", None) is not None and getattr(sdk, "websockets", None) is not None:
            pytest.skip("aiohttp/websockets are installed in this environment")
        client = DistributedAIClient()
        with pytest.raises(ImportError, match="aiohttp"):
            _run(client.connect())


class TestSyncWrapper:
    def test_loop_management(self) -> None:
        sync_client = DistributedAISyncClient()
        loop = sync_client._get_loop()
        assert loop is sync_client._get_loop()

    def test_context_manager_connects_and_disconnects(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[str] = []

        async def fake_connect(self: Any, node_id: str | None = None) -> str:
            calls.append("connect")
            return "node-1"

        async def fake_disconnect(self: Any) -> None:
            calls.append("disconnect")

        monkeypatch.setattr(DistributedAIClient, "connect", fake_connect)
        monkeypatch.setattr(DistributedAIClient, "disconnect", fake_disconnect)

        sync_client = DistributedAISyncClient()
        with sync_client as entered:
            assert entered is sync_client
            assert calls == ["connect"]
        assert calls == ["connect", "disconnect"]
