"""
Actual Model Inference Engine for Distributed AI
Integrates with transformers for real model inference on shards.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator, cast
from contextlib import asynccontextmanager

try:
    import torch
    import torch.nn as nn

    HAS_TORCH = True
except ImportError:  # pragma: no cover - optional runtime dep
    torch = cast(Any, None)
    nn = cast(Any, None)
    HAS_TORCH = False

try:
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        PreTrainedModel,
        PreTrainedTokenizer,
        TextIteratorStreamer,
    )

    HAS_TRANSFORMERS = True
except ImportError:  # pragma: no cover - optional runtime dep
    AutoModelForCausalLM = cast(Any, None)  # type: ignore[misc]
    AutoTokenizer = cast(Any, None)  # type: ignore[misc]
    PreTrainedModel = cast(Any, None)  # type: ignore[misc]
    PreTrainedTokenizer = cast(Any, None)
    TextIteratorStreamer = cast(Any, None)  # type: ignore[misc]
    HAS_TRANSFORMERS = False
from threading import Thread

logger = logging.getLogger(__name__)


@dataclass
class InferenceRequest:
    request_id: str
    model_id: str
    prompt: str
    params: dict[str, Any] = field(default_factory=dict)
    requester_id: str = ""
    timestamp: float = 0.0
    max_tokens: int = 256
    temperature: float = 0.7
    top_p: float = 0.9
    stream: bool = False


@dataclass
class InferenceResponse:
    request_id: str
    model_id: str = ""
    text: str = ""
    tokens_generated: int = 0
    latency_ms: float = 0.0
    nodes_involved: list[str] = field(default_factory=list)
    success: bool = False
    error: str | None = None


@dataclass
class ShardConfig:
    """Configuration for a model shard"""
    model_id: str
    shard_index: int
    total_shards: int
    layer_range: tuple[int, int]  # (start_layer, end_layer)
    device: str = "auto"
    dtype: str = "float16"
    max_length: int = 4096


@dataclass
class InferenceResult:
    """Result from shard inference"""
    output: str
    tokens: int
    latency_ms: float
    success: bool
    error: str | None = None


class ShardInferenceEngine:
    """
    Runs inference on a specific model shard.
    Handles loading only the assigned layers.
    """

    def __init__(self, config: ShardConfig):
        self.config = config
        self.model: PreTrainedModel | None = None
        self.tokenizer: PreTrainedTokenizer | None = None
        self.loaded = False
        self._lock = asyncio.Lock()

    def _resolve_device_and_dtype(self) -> tuple[str, Any]:
        """Resolve target device and torch dtype for loading."""
        if not HAS_TORCH:
            return "cpu", "float32"
        if self.config.device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        else:
            device = self.config.device
        dtype_map = {
            "float16": torch.float16,
            "bfloat16": torch.bfloat16,
            "float32": torch.float32,
        }
        return device, dtype_map.get(self.config.dtype, torch.float16)

    async def load(self, model_path: str) -> bool:
        """Load model shard (only assigned layers)"""
        if not HAS_TRANSFORMERS:
            logger.error("transformers is not installed: pip install transformers")
            return False
        if not HAS_TORCH:
            logger.error("torch is not installed: pip install torch")
            return False
        async with self._lock:
            if self.loaded:
                return True

            try:
                logger.info(f"Loading shard {self.config.shard_index} of {self.config.model_id}")

                device, torch_dtype = self._resolve_device_and_dtype()

                # Load tokenizer
                self.tokenizer = cast(Any, AutoTokenizer.from_pretrained(
                    model_path,
                    trust_remote_code=True,
                    padding_side="left"
                ))
                if self.tokenizer is not None and self.tokenizer.pad_token is None:
                    self.tokenizer.pad_token = self.tokenizer.eos_token or "<pad>"

                # Load full model first (for now - later we'll load only shard layers)
                # TODO: Implement actual layer sharding with pipeline parallelism
                self.model = AutoModelForCausalLM.from_pretrained(
                    model_path,
                    torch_dtype=torch_dtype,
                    device_map="auto" if device == "cuda" else None,
                    trust_remote_code=True,
                    low_cpu_mem_usage=True,
                )

                if device == "cpu" and self.model is not None:
                    self.model = cast(Any, self.model).to(device)

                self.model.eval()
                self.loaded = True
                logger.info(f"Shard {self.config.shard_index} loaded on {device}")
                return True

            except Exception as e:
                logger.error(f"Failed to load shard {self.config.shard_index}: {e}")
                return False

    async def unload(self) -> None:
        """Unload model to free memory"""
        async with self._lock:
            if self.model:
                del self.model
                self.model = None
            if self.tokenizer:
                del self.tokenizer
                self.tokenizer = None
            self.loaded = False
            torch.cuda.empty_cache()
            logger.info(f"Shard {self.config.shard_index} unloaded")

    @asynccontextmanager
    async def inference_session(self, model_path: str) -> AsyncGenerator["ShardInferenceEngine", None]:
        """Context manager for inference session"""
        success = await self.load(model_path)
        if not success:
            raise RuntimeError(f"Failed to load shard {self.config.shard_index}")
        try:
            yield self
        finally:
            # Keep loaded for reuse - unload on explicit call
            pass

    def _prepare_input(self, text: str, is_first: bool, is_last: bool) -> dict[str, Any]:
        """Prepare input for this shard"""
        # For pipeline parallelism:
        # - First shard: tokenize input text
        # - Middle shards: receive hidden states from previous
        # - Last shard: generate from hidden states
        if is_first:
            # Tokenize input text
            if self.tokenizer is None:
                raise RuntimeError("Model not loaded")
            inputs = self.tokenizer(
                text,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=self.config.max_length
            )
            return {"input_ids": inputs["input_ids"], "attention_mask": inputs["attention_mask"]}
        else:
            # For middle/last shards, we'd receive hidden states
            # This is a simplified version - real impl would pass tensors
            return {"hidden_states": text}  # text would be tensor in real impl

    def _extract_output(self, outputs: Any, is_last: bool) -> str:
        """Extract output from model outputs"""
        if is_last:
            # Generate tokens from last shard
            if hasattr(outputs, 'logits') and self.tokenizer is not None:
                next_token_logits = outputs.logits[:, -1, :]
                next_token = torch.argmax(next_token_logits, dim=-1)
                return str(self.tokenizer.decode(next_token[0], skip_special_tokens=True))
        else:
            # Return hidden states for next shard
            if hasattr(outputs, 'last_hidden_state'):
                return str(outputs.last_hidden_state)
        return ""

    async def infer(
        self,
        input_data: Any,
        is_first: bool,
        is_last: bool,
        generation_config: dict[str, Any] | None = None
    ) -> InferenceResult:
        """Run inference on this shard"""
        if not self.loaded or self.model is None or self.tokenizer is None:
            raise RuntimeError("Model not loaded")

        start_time = time.time()
        generation_config = generation_config or {}

        try:
            # Prepare input
            model_input = self._prepare_input(input_data, is_first, is_last)

            # Move to device
            device = next(self.model.parameters()).device
            model_input = {k: v.to(device) if hasattr(v, 'to') else v
                           for k, v in model_input.items()}

            # Run inference
            with torch.no_grad():
                if is_first:
                    # First shard: forward pass through assigned layers
                    outputs = self.model(**model_input, output_hidden_states=True)
                    hidden_states = outputs.hidden_states[-1]  # Last layer output
                else:
                    # Middle/last shard: continue from hidden states
                    hidden_states = model_input.get("hidden_states")
                    if isinstance(hidden_states, str):
                        # This is a placeholder - real impl would pass tensors
                        pass

                    # Run through assigned layers
                    # This requires model surgery to run only specific layers
                    # For now, run full model (simplified)
                    outputs = self.model(**model_input, output_hidden_states=True)
                    hidden_states = outputs.hidden_states[-1]

            # Extract output
            if is_last:
                # Generate next token
                gen_config = {
                    "max_new_tokens": generation_config.get("max_new_tokens", 50),
                    "temperature": generation_config.get("temperature", 0.7),
                    "top_p": generation_config.get("top_p", 0.9),
                    "do_sample": generation_config.get("temperature", 0.7) > 0,
                    "pad_token_id": self.tokenizer.pad_token_id,
                    "eos_token_id": self.tokenizer.eos_token_id,
                }

                # Generate
                input_ids = model_input.get("input_ids")
                if input_ids is not None:
                    generated = cast(Any, cast(Any, self.model).generate(input_ids, **gen_config))
                    new_tokens = generated[0][input_ids.shape[1]:]
                    output_text = self.tokenizer.decode(new_tokens, skip_special_tokens=True)
                    tokens = len(new_tokens)
                else:
                    output_text = ""
                    tokens = 0
            else:
                # Return hidden states for next shard (serialized)
                output_text = cast(Any, hidden_states).cpu().numpy().tobytes()
                tokens = 0

            latency_ms = (time.time() - start_time) * 1000

            return InferenceResult(
                output=str(output_text),
                tokens=tokens,
                latency_ms=latency_ms,
                success=True
            )

        except Exception as e:
            logger.error(f"Inference error on shard {self.config.shard_index}: {e}")
            return InferenceResult(
                output="",
                tokens=0,
                latency_ms=(time.time() - start_time) * 1000,
                success=False,
                error=str(e)
            )

    async def stream_infer(
        self,
        input_data: Any,
        is_first: bool,
        is_last: bool,
        generation_config: dict[str, Any] | None = None
    ) -> AsyncGenerator[str, None]:
        """Stream inference tokens"""
        if not self.loaded or self.model is None or self.tokenizer is None:
            raise RuntimeError("Model not loaded")

        if not is_last:
            # Non-last shards don't stream tokens
            result = await self.infer(input_data, is_first, is_last, generation_config)
            if result.success:
                yield result.output
            return

        # Last shard: stream tokens
        generation_config = generation_config or {}
        gen_config = {
            "max_new_tokens": generation_config.get("max_new_tokens", 50),
            "temperature": generation_config.get("temperature", 0.7),
            "top_p": generation_config.get("top_p", 0.9),
            "do_sample": generation_config.get("temperature", 0.7) > 0,
            "pad_token_id": self.tokenizer.pad_token_id,
            "eos_token_id": self.tokenizer.eos_token_id,
        }

        # Prepare input
        model_input = self._prepare_input(input_data, True, True)
        device = next(self.model.parameters()).device
        input_ids = model_input.get("input_ids", torch.tensor([[self.tokenizer.eos_token_id]])).to(device)

        # Stream generation
        streamer = TextIteratorStreamer(
            self.tokenizer,
            skip_prompt=True,
            skip_special_tokens=True
        )

        generation_kwargs = dict(
            input_ids=input_ids,
            streamer=streamer,
            **gen_config
        )

        thread = Thread(target=cast(Any, self.model.generate), kwargs=generation_kwargs)
        thread.start()

        for token in streamer:
            yield token

        thread.join()


class ModelManager:
    """
    Manages multiple shard engines across the node.
    """

    def __init__(self, model_dir: str = "./models"):
        self.model_dir = Path(model_dir)
        self.engines: dict[str, ShardInferenceEngine] = {}
        self._lock = asyncio.Lock()

    async def get_engine(self, config: ShardConfig) -> ShardInferenceEngine:
        """Get or create inference engine for a shard"""
        key = f"{config.model_id}:{config.shard_index}"
        async with self._lock:
            if key not in self.engines:
                self.engines[key] = ShardInferenceEngine(config)
            return self.engines[key]

    async def load_shard(self, model_id: str, shard_index: int, total_shards: int,
                         model_path: str) -> bool:
        """Load a specific shard"""
        config = ShardConfig(
            model_id=model_id,
            shard_index=shard_index,
            total_shards=total_shards,
            layer_range=(0, 0)  # Will be calculated
        )
        engine = await self.get_engine(config)
        return await engine.load(model_path)

    async def unload_shard(self, model_id: str, shard_index: int) -> None:
        """Unload a shard"""
        key = f"{model_id}:{shard_index}"
        async with self._lock:
            if key in self.engines:
                await self.engines[key].unload()
                del self.engines[key]

    async def unload_all(self) -> None:
        """Unload all shards"""
        async with self._lock:
            for engine in self.engines.values():
                await engine.unload()
            self.engines.clear()


# ============================================================================
# Pipeline Parallelism Helper (for true layer sharding)
# ============================================================================

class PipelineParallelModel:
    """
    Implements pipeline parallelism for transformer models.
    Splits model layers across multiple devices/nodes.
    """

    def __init__(self, model: PreTrainedModel, num_stages: int):
        self.model = model
        self.num_stages = num_stages
        self.stages = self._split_model()

    def _split_model(self) -> list[Any]:
        """Split model into pipeline stages"""
        # Get all transformer layers
        if hasattr(self.model, 'transformer'):
            layers = cast(Any, self.model).transformer.h  # GPT-style
        elif hasattr(self.model, 'model'):
            layers = cast(Any, self.model).model.layers  # LLaMA-style
        else:
            raise ValueError("Unknown model architecture")

        total_layers = len(cast(Any, layers))
        layers_per_stage = (total_layers + self.num_stages - 1) // self.num_stages

        stages = []
        for i in range(self.num_stages):
            start = i * layers_per_stage
            end = min((i + 1) * layers_per_stage, total_layers)
            stage_layers = nn.ModuleList(cast(Any, layers)[start:end])
            stages.append(stage_layers)

        return stages

    def forward_stage(self, stage_idx: int, hidden_states: Any, attention_mask: Any = None) -> Any:
        """Forward pass through a specific stage"""
        stage = self.stages[stage_idx]
        for layer in stage:
            outputs = layer(hidden_states, attention_mask=attention_mask)
            hidden_states = outputs[0] if isinstance(outputs, tuple) else outputs
        return hidden_states
