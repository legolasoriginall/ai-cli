"""
Inference Coordinator for Distributed AI
"""

import asyncio
import time
from typing import Any, Callable, cast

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
        self.pending_requests: dict[str, asyncio.Future[Any]] = {}
        self.active_inferences: dict[str, InferenceRequest] = {}

        # Local inference engine for shards this node runs
        self.model_manager = ModelManager()
        self.local_engines: dict[str, ShardInferenceEngine] = {}

        # Register handlers
        network.on("inference_request", self._handle_inference_request)
        network.on("inference_response", self._handle_inference_response)
        network.on("shard_assignment", self._handle_shard_assignment)

    async def coordinate_inference(self, request: InferenceRequest) -> InferenceResponse:
        """Coordinate distributed inference for a request."""
        model_id = request.model_id
        locations = self.registry.get_shard_locations(model_id)

        if not locations:
            # No sharded model available — fall back to a local free backend so a
            # single node works out of the box as a "free AI cloud" endpoint.
            return await self._fallback_inference(request)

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

    def _fallback_candidates(self, model: str) -> list[tuple[str, str]]:
        explicit = model.split("/", 1)[0] if model.startswith(("ollama/", "lmstudio/", "opencode/")) else None
        candidates = [(explicit, model)] if explicit else []
        candidates.extend([
            ("ollama", (model if not explicit else "") or "qwen2.5:0.5b"),
            ("lmstudio", (model if not explicit else "") or "qwen2.5-1.5b-instruct"),
            ("opencode", (model if not explicit else "") or "opencode/big-pickle"),
        ])
        seen: set[tuple[str, str]] = set()
        ordered = []
        for item in candidates:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    def _try_local_backend(self, provider: str, model: str, prompt: str, system: str,
                           history: str, max_tokens: int, temperature: float, top_p: float) -> str:
        name = model.split("/", 1)[-1] if model.startswith(f"{provider}/") else model
        gen: Callable[..., str]
        if provider == "ollama":
            from ollama_provider import generate as gen
            return gen(prompt, model=name, system=system, history=history,
                       temperature=temperature, top_p=top_p, max_tokens=max_tokens)
        if provider == "lmstudio":
            from lmstudio_provider import generate as gen
            return gen(prompt, model=name, system=system, history=history,
                       temperature=temperature, top_p=top_p, max_tokens=max_tokens)
        from opencode_provider import generate as gen
        return gen(prompt, model=model or "opencode/big-pickle", system=system, history=history)

    async def _fallback_inference(self, request: InferenceRequest) -> InferenceResponse:
        """Serve inference via a local free backend when no shard is available."""
        start = time.time()
        prompt = request.prompt
        model_id = (request.model_id or "").strip()
        model = "" if model_id in ("free-auto", "auto", "free", "default") else model_id
        params = request.params or {}
        opts = {
            "system": params.get("system", ""),
            "history": params.get("history", ""),
            "max_tokens": int(params.get("max_tokens", request.max_tokens or 256)),
            "temperature": float(params.get("temperature", request.temperature or 0.7)),
            "top_p": float(params.get("top_p", request.top_p or 0.9)),
        }

        def _call() -> tuple[str, list[str]]:
            errors = []
            for provider, m in self._fallback_candidates(model):
                try:
                    text = self._try_local_backend(provider, m, prompt, **opts)
                    return text, [f"local:{provider}"]
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{provider}: {e}")
            raise RuntimeError("No free backend available. " + " | ".join(errors[-3:]))

        try:
            text, nodes = await asyncio.to_thread(_call)
            latency = (time.time() - start) * 1000
            return InferenceResponse(
                request_id=request.request_id, model_id=model_id or "free-auto", text=text,
                tokens_generated=len((text or "").split()), latency_ms=latency,
                nodes_involved=nodes, success=True, error=None,
            )
        except Exception as e:  # noqa: BLE001
            latency = (time.time() - start) * 1000
            return InferenceResponse(
                request_id=request.request_id, model_id=model_id or "free-auto", text="",
                tokens_generated=0, latency_ms=latency, nodes_involved=[],
                success=False, error=str(e),
            )

    def _build_pipeline(self, request: "InferenceRequest",
                        locations: dict[int, list[str]]) -> list[dict[str, Any]]:
        """Build execution pipeline for distributed inference"""
        pipeline: list[dict[str, Any]] = []

        for shard_idx in sorted(locations.keys()):
            nodes = locations[shard_idx]
            if not nodes:
                continue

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
                                 pipeline: list[dict[str, Any]]) -> dict[str, Any]:
        """Execute inference pipeline across nodes"""
        current_input = request.prompt
        nodes_involved: list[str] = []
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

            future: asyncio.Future[Any] = asyncio.Future()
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

    async def _handle_inference_request(self, data: dict[str, Any], sender: Any) -> None:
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

    async def _execute_local_shard(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Execute a shard locally using actual model inference"""
        model_id = payload.get("model_id")
        shard_index = payload.get("shard_index")
        is_first = payload.get("is_first", False)
        is_last = payload.get("is_last", False)

        # Get or create engine for this shard
        engine_key = f"{model_id}:{shard_index}"
        if engine_key not in self.local_engines:
            config = ShardConfig(
                model_id=cast(str, model_id),
                shard_index=cast(int, shard_index),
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

    async def _handle_inference_response(self, data: dict[str, Any], sender: Any) -> None:
        """Handle response from shard node"""
        payload = data.get("payload", {})
        request_id = payload.get("request_id")

        if request_id in self.pending_requests:
            future = self.pending_requests.pop(request_id)
            future.set_result(payload)

    async def _handle_shard_assignment(self, data: dict[str, Any], sender: Any) -> None:
        """Handle shard assignment from coordinator"""
        pass
