from distributed_ai.sharding import ModelRegistry, ModelShard, ModelSharder


def _shard(model_id: str = "m", idx: int = 0) -> ModelShard:
    return ModelShard(
        model_id=model_id,
        shard_index=idx,
        total_shards=2,
        layer_range=(idx * 16, (idx + 1) * 16),
        size_mb=10.0,
        checkpoint_hash="abc",
        required_memory_mb=100.0,
    )


class TestModelSharder:
    def test_shard_model_splits_layers(self) -> None:
        shards = ModelSharder.shard_model("m", 4)
        assert len(shards) == 4
        assert [s.shard_index for s in shards] == [0, 1, 2, 3]
        assert shards[0].layer_range == (0, 8)
        assert shards[-1].layer_range == (24, 32)

    def test_shard_model_custom_layer_count(self) -> None:
        shards = ModelSharder.shard_model("m", 2, {"num_layers": 10})
        assert [s.layer_range for s in shards] == [(0, 5), (5, 10)]

    def test_shard_model_more_shards_than_layers(self) -> None:
        # layers_per_shard is clamped to >= 1, and the last shard takes the tail
        shards = ModelSharder.shard_model("m", 3, {"num_layers": 2})
        assert len(shards) == 3
        assert shards[-1].layer_range[1] == 2

    def test_get_shard_for_layer_round_robin(self) -> None:
        assert ModelSharder.get_shard_for_layer("m", 0, 4) == 0
        assert ModelSharder.get_shard_for_layer("m", 5, 4) == 1
        assert ModelSharder.get_shard_for_layer("m", 8, 4) == 0


class TestModelRegistry:
    def test_register_and_locations(self) -> None:
        reg = ModelRegistry()
        reg.register_node_shards("n1", [_shard(idx=0), _shard(idx=1)])
        reg.register_node_shards("n2", [_shard(idx=0)])
        # n2's shard 0 overwrites n1's shard 0 in the models dict
        assert reg.get_shard_locations("m") == {0: ["n2"], 1: ["n1"]}
        assert reg.get_shard_locations("unknown") == {}
