"""
Model Sharding and Registry for Distributed AI
"""

from dataclasses import dataclass
from typing import Any


@dataclass
class ModelShard:
    """A shard of a model that can run independently"""
    model_id: str
    shard_index: int
    total_shards: int
    layer_range: tuple[int, int]
    size_mb: float
    checkpoint_hash: str
    required_memory_mb: float


class ModelSharder:
    """
    Handles splitting models into shards that can run on different nodes.
    """

    @staticmethod
    def shard_model(model_id: str, num_shards: int,
                    layer_config: dict[str, Any] | None = None) -> list[Any]:
        """
        Split a model into shards.
        For transformer models, each shard gets a range of layers.
        """
        # Default: assume standard transformer with 32 layers
        total_layers = layer_config.get("num_layers", 32) if layer_config else 32
        layers_per_shard = max(1, total_layers // num_shards)

        shards: list[Any] = []
        for i in range(num_shards):
            start = i * layers_per_shard
            end = min((i + 1) * layers_per_shard, total_layers)
            if i == num_shards - 1:
                end = total_layers

            from .network import ModelShard
            shard = ModelShard(
                model_id=model_id,
                shard_index=i,
                total_shards=num_shards,
                layer_range=(start, end),
                size_mb=0,
                checkpoint_hash="",
                required_memory_mb=0
            )
            shards.append(shard)

        return shards

    @staticmethod
    def get_shard_for_layer(model_id: str, layer: int, total_shards: int) -> int:
        """Determine which shard handles a given layer"""
        return layer % total_shards


class ModelRegistry:
    """
    Registry of available models and their shards across the network.
    """

    def __init__(self) -> None:
        self.models: dict[str, dict[str, Any]] = {}
        self.node_shards: dict[str, list[Any]] = {}

    def register_node_shards(self, node_id: str, shards: list[Any]) -> None:
        """Register shards available on a node"""
        self.node_shards[node_id] = shards
        for shard in shards:
            if shard.model_id not in self.models:
                self.models[shard.model_id] = {"shards": {}, "nodes": {}}
            self.models[shard.model_id]["shards"][shard.shard_index] = shard
            self.models[shard.model_id]["nodes"][node_id] = shard

    def unregister_node(self, node_id: str) -> None:
        """Remove node from registry"""
        if node_id in self.node_shards:
            for shard in self.node_shards[node_id]:
                if shard.model_id in self.models:
                    self.models[shard.model_id]["nodes"].pop(node_id, None)
                    if not self.models[shard.model_id]["nodes"]:
                        del self.models[shard.model_id]
            del self.node_shards[node_id]

    def get_shard_locations(self, model_id: str) -> dict[int, list[str]]:
        """Get which nodes have which shards for a model"""
        if model_id not in self.models:
            return {}
        locations: dict[int, list[str]] = {}
        for shard_idx, shard in self.models[model_id]["shards"].items():
            nodes = [nid for nid, s in self.models[model_id]["nodes"].items()
                     if s.shard_index == shard_idx]
            locations[shard_idx] = nodes
        return locations

    def find_best_node_for_shard(self, model_id: str, shard_idx: int,
                                  exclude: set[str] | None = None) -> str | None:
        """Find best node to run a specific shard"""
        if model_id not in self.models:
            return None

        exclude = exclude or set()
        candidates: list[tuple[str, float]] = [
            (nid, float(getattr(shard, "reputation", 1.0)))
            for nid, shard in self.models[model_id]["nodes"].items()
            if shard.shard_index == shard_idx and nid not in exclude
        ]

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates[0][0]
