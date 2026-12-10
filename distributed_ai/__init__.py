"""Distributed AI Network - Tor-like P2P AI Inference Network

A decentralized AI inference network that:
- Runs without central servers
- Distributes model shards across nodes
- Coordinates inference via P2P
- Accessible via web UI
- Works on consumer hardware
"""

from typing import Any

__version__ = "0.1.0"

# Lazy import map: name -> (module, attribute). Modules are imported on first
# access so optional heavy dependencies (torch, cryptography, aiohttp, ...)
# do not break ``import distributed_ai`` on minimal installs.
_LAZY = {
    "P2PNetwork": (".network", "P2PNetwork"),
    "NodeRole": (".network", "NodeRole"),
    "NodeInfo": (".network", "NodeInfo"),
    "ModelShard": (".network", "ModelShard"),
    "ModelSharder": (".sharding", "ModelSharder"),
    "ModelRegistry": (".sharding", "ModelRegistry"),
    "InferenceCoordinator": (".coordinator", "InferenceCoordinator"),
    "InferenceRequest": (".inference", "InferenceRequest"),
    "InferenceResponse": (".inference", "InferenceResponse"),
    "ShardInferenceEngine": (".inference", "ShardInferenceEngine"),
    "ModelManager": (".inference", "ModelManager"),
    "ShardConfig": (".inference", "ShardConfig"),
    "InferenceResult": (".sdk", "InferenceResult"),
    "PipelineParallelModel": (".inference", "PipelineParallelModel"),
    "WebUI": (".web_ui", "WebUI"),
    "DistributedAI": (".node", "DistributedAI"),
    "KeyManager": (".encryption", "KeyManager"),
    "ModelEncryptor": (".encryption", "ModelEncryptor"),
    "SecureInferenceChannel": (".encryption", "SecureInferenceChannel"),
    "EncryptedModelStore": (".encryption", "EncryptedModelStore"),
    "TokenEconomy": (".incentives", "TokenEconomy"),
    "IncentiveManager": (".incentives", "IncentiveManager"),
    "Transaction": (".incentives", "Transaction"),
    "TransactionType": (".incentives", "TransactionType"),
    "WebRTCSignalingServer": (".webrtc", "WebRTCSignalingServer"),
    "WebRTCSignal": (".webrtc", "WebRTCSignal"),
    "WebRTCPeer": (".webrtc", "WebRTCPeer"),
    "SignalingMessageType": (".webrtc", "SignalingMessageType"),
    "PWAConfig": (".pwa", "PWAConfig"),
    "PWAManager": (".pwa", "PWAManager"),
    "FederatedServer": (".federated", "FederatedServer"),
    "FederatedLearningManager": (".federated", "FederatedLearningManager"),
    "FederatedConfig": (".federated", "FederatedConfig"),
    "FederatedAlgorithm": (".federated", "FederatedAlgorithm"),
    "AggregationStrategy": (".federated", "AggregationStrategy"),
    "ClientUpdate": (".federated", "ClientUpdate"),
    "FedAvg": (".federated", "FedAvg"),
    "FedProx": (".federated", "FedProx"),
    "SCAFFOLD": (".federated", "SCAFFOLD"),
}

_cache: dict[str, Any] = {}


def __getattr__(name: str) -> Any:
    if name in _cache:
        return _cache[name]
    if name in _LAZY:
        import importlib
        module_name, attr = _LAZY[name]
        module = importlib.import_module(module_name, __name__)
        value = getattr(module, attr)
        _cache[name] = value
        return value
    # Allow submodule access (e.g. distributed_ai.node) for patching/tests.
    try:
        import importlib
        module = importlib.import_module(f".{name}", __name__)
        _cache[name] = module
        return module
    except ImportError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY.keys())
