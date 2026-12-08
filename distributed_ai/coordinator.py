"""
Inference Coordinator for Distributed AI
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Any

from .network import P2PNetwork
from .sharding import ModelRegistry
from .inference import (
    InferenceRequest,
    InferenceResponse,
    ShardInferenceEngine,
    ModelManager,
    ShardConfig,
)


class InferenceCoordinator:
    """
    Coordinates distributed inference across shards.
    """

    def __init__(self, network: "P2PNetwork", registry: "ModelRegistry", node_id: str, model_dir: str = "./models"):
        self.network = network
        self.registry = registry
        self.node_id = node_id
        self.pending_requests: Dict[str, asyncio.Future] = {}
        self.active_inferences: Dict[str, InferenceRequest] = {}

        # Local inference engine for shards this node runs
        self.model_manager = ModelManager()
        self.local_engines: Dict[str, ShardInferenceEngine] = {}

        # Register handlers
        network.on("inference_request", self._handle_inference_request)
        network.on("inference_response", self._handle_inference_response)
        network.on("shard_assignment", self._handle_shard_assignment)

    async def coordinate_inference(self, request: InferenceRequest) -> InferenceResponse:
        """Coordinate distributed inference for a request."""
        model_id = request.model_id
        locations = self.registry.get_shard_locations(model_id)

        if not locations:
            return InferenceResponse(
                request_id=request.request_id,
                model_id=model_id,
                text="",
                tokens_generated=0,
                latency_ms=0,
                nodes_involved=[],
                success=False,
                error=f"Model {model_id} not available in network"
            )

        pipeline = self._build_pipeline(request, locations)
        start_time = time.time()
        result = await self._execute_pipeline(request, pipeline)
        latency = (time.time() - start_time) * 1000

        return InferenceResponse(
            request_id=request.request_id,
            model_id=model_id,
            text=result.get("text", ""),
            tokens_generated=result.get("tokens", 0),
            latency_ms=latency,
            nodes_involved=result.get("nodes", []),
            success=result.get("success", False),
            error=result.get("error")
        )

    def _build_pipeline(self, request: "InferenceRequest",
                        locations: Dict[int, List[str]]) -> List[Dict]:
        """Build execution pipeline for distributed inference"""
        pipeline = []

        for shard_idx in sorted(locations.keys()):
            nodes = locations[shard_idx]
            if not nodes:
                continue

            # Import here to avoid circular import
            from .sharding import ModelRegistry
            node = self.registry.find_best_node_for_shard(
                request.model_id, shard_idx
            )

            if node:
                pipeline.append({
                    "shard_index": shard_idx,
                    "node_id": node,
                    "is_first": shard_idx == min(locations.keys()),
                    "is_last": shard_idx == max(locations.keys())
                })

        return pipeline

    async def _execute_pipeline(self, request: InferenceRequest,
                                 pipeline: List[Dict]) -> dict:
        """Execute inference pipeline across nodes"""
        current_input = request.prompt
        nodes_involved = []
        total_tokens = 0

        for i, step in enumerate(pipeline):
            node_id = step["node_id"]
            shard_idx = step["shard_index"]

            shard_request = {
                "request_id": request.request_id,
                "model_id": request.model_id,
                "shard_index": step["shard_index"],
                "input": current_input,
                "params": request.params,
                "is_first": step["is_first"],
                "is_last": step["is_last"]
            }

            future = asyncio.Future()
            self.pending_requests[request.request_id] = future

            await self.network.send(node_id, "inference_request", shard_request)

            try:
                response = await asyncio.wait_for(future, timeout=120)
            except asyncio.TimeoutError:
                return {
                    "success": False,
                    "error": f"Timeout at shard {shard_idx} on node {node_id}",
                    "nodes": nodes_involved
                }

            if not response.get("success"):
                return {
                    "success": False,
                    "error": response.get("error", "Shard execution failed"),
                    "nodes": nodes_involved
                }

            current_input = response.get("output", "")
            nodes_involved.append(node_id)
            total_tokens += response.get("tokens", 0)

        return {
            "success": True,
            "text": current_input,
            "tokens": total_tokens,
            "nodes": nodes_involved
        }

    async def _handle_inference_request(self, data: dict, sender):
        """Handle incoming inference request (this node is a worker)"""
        payload = data.get("payload", {})
        request_id = payload.get("request_id")

        try:
            result = await self._execute_local_shard(payload)
            await self.network.send(data["from"], "inference_response", {
                "request_id": request_id,
                "success": True,
                "output": result.get("output", ""),
                "tokens": result.get("tokens", 0)
            })
        except Exception as e:
            await self.network.send(data["from"], "inference_response", {
                "request_id": request_id,
                "success": False,
                "error": str(e)
            })

    async def _execute_local_shard(self, payload: dict) -> dict:
        """Execute a shard locally using actual model inference"""
        model_id = payload.get("model_id")
        shard_index = payload.get("shard_index")
        input_data = payload.get("input")
        params = payload.get("params", {})
        is_first = payload.get("is_first", False)
        is_last = payload.get("is_last", False)

        # Get or create engine for this shard
        engine_key = f"{model_id}:{shard_index}"
        if engine_key not in self.local_engines:
            # Create engine config
            from .inference import ShardConfig
            config = ShardConfig(
                model_id=model_id,
                shard_index=shard_index,
                total_shards=payload.get("total_shards", 1),
                layer_range=(0, 0)  # Will be calculated
            )
            engine = ShardInferenceEngine(config)
            self.local_engines[engine_key] = engine

            # Load model
            model_path = f"./models/{model_id}"
            loaded = await engine.load(model_path)
            if not loaded:
                raise RuntimeError(f"Failed to load shard {shard_index} for {model_id}")

        engine = self.local_engines[engine_key]

        # Run inference
        is_first = payload.get("is_first", False)
        is_last = payload.get("is_last", False)
        generation_config = payload.get("params", {})

        result = await engine.infer(
            input_data=payload.get("input"),
            is_first=is_first,
            is_last=is_last,
            generation_config=payload.get("params", {})
        )

        return {
            "output": result.output,
            "tokens": result.tokens,
            "success": result.success,
            "error": result.error
        }

    async def _handle_inference_response(self, data: dict, sender):
        """Handle response from shard node"""
        payload = data.get("payload", {})
        request_id = payload.get("request_id")

        if request_id in self.pending_requests:
            future = self.pending_requests.pop(request_id)
            future.set_result(payload)

    async def _handle_shard_assignment(self, data: dict, sender):
        """Handle shard assignment from coordinator"""
        pass


import time
import json
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Any