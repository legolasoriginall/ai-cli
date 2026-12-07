"""Multi-model routing for ai-cli.

Routes tasks to the most appropriate model based on:
- Task type (coding, reasoning, quick answers, etc.)
- Model capabilities (context window, tools, vision, etc.)
- Cost optimization (prefer cheaper models for simple tasks)
- Latency requirements
- Availability/fallback chains

Supports both local and cloud models with automatic fallback.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from enum import Enum


class TaskType(Enum):
    """Types of tasks for model routing."""
    CODING = "coding"
    REASONING = "reasoning"
    QUICK_ANSWER = "quick_answer"
    PLANNING = "planning"
    SUMMARIZATION = "summarization"
    EXTRACTION = "extraction"
    GENERAL = "general"


class ModelCapability(Enum):
    """Model capabilities."""
    TOOLS = "tools"
    VISION = "vision"
    LONG_CONTEXT = "long_context"
    STRUCTURED_OUTPUT = "structured_output"
    CODE_EXECUTION = "code_execution"


@dataclass(frozen=True)
class ModelProfile:
    """Profile of a model for routing decisions."""
    name: str
    provider: str  # "local", "openai", "anthropic", "ollama", "opencode", "free"
    task_affinity: dict[TaskType, float] = field(default_factory=dict)  # 0-1 score
    capabilities: set[ModelCapability] = field(default_factory=set)
    cost_per_1k_tokens: float = 0.0  # USD
    avg_latency_ms: int = 1000
    max_context_tokens: int = 4096
    max_output_tokens: int = 2048
    supports_streaming: bool = True
    requires_api_key: bool = False
    fallback_models: list[str] = field(default_factory=list)
    
    def score_for_task(self, task_type: TaskType) -> float:
        """Get affinity score for a task type (0-1)."""
        return self.task_affinity.get(task_type, 0.5)


# Default model profiles - can be extended via config
DEFAULT_MODELS: dict[str, ModelProfile] = {
    # Local models (via llama.cpp/ollama)
    "llama3.1:8b": ModelProfile(
        name="llama3.1:8b",
        provider="ollama",
        task_affinity={
            TaskType.CODING: 0.7,
            TaskType.REASONING: 0.6,
            TaskType.QUICK_ANSWER: 0.9,
            TaskType.PLANNING: 0.6,
            TaskType.SUMMARIZATION: 0.8,
            TaskType.EXTRACTION: 0.8,
            TaskType.GENERAL: 0.7,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.STRUCTURED_OUTPUT},
        cost_per_1k_tokens=0.0,
        avg_latency_ms=500,
        max_context_tokens=8192,
        max_output_tokens=2048,
    ),
    "llama3.1:70b": ModelProfile(
        name="llama3.1:70b",
        provider="ollama",
        task_affinity={
            TaskType.CODING: 0.9,
            TaskType.REASONING: 0.9,
            TaskType.QUICK_ANSWER: 0.5,
            TaskType.PLANNING: 0.9,
            TaskType.SUMMARIZATION: 0.9,
            TaskType.EXTRACTION: 0.9,
            TaskType.GENERAL: 0.9,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.STRUCTURED_OUTPUT, ModelCapability.LONG_CONTEXT},
        cost_per_1k_tokens=0.0,
        avg_latency_ms=3000,
        max_context_tokens=32768,
        max_output_tokens=4096,
    ),
    "codellama:13b": ModelProfile(
        name="codellama:13b",
        provider="ollama",
        task_affinity={
            TaskType.CODING: 0.95,
            TaskType.REASONING: 0.7,
            TaskType.QUICK_ANSWER: 0.6,
            TaskType.PLANNING: 0.7,
            TaskType.SUMMARIZATION: 0.6,
            TaskType.EXTRACTION: 0.7,
            TaskType.GENERAL: 0.6,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.CODE_EXECUTION, ModelCapability.STRUCTURED_OUTPUT},
        cost_per_1k_tokens=0.0,
        avg_latency_ms=1000,
        max_context_tokens=16384,
        max_output_tokens=4096,
    ),
    # OpenCode/Blockrun providers (free)
    "opencode/gpt-4o-mini": ModelProfile(
        name="opencode/gpt-4o-mini",
        provider="opencode",
        task_affinity={
            TaskType.CODING: 0.85,
            TaskType.REASONING: 0.8,
            TaskType.QUICK_ANSWER: 0.9,
            TaskType.PLANNING: 0.8,
            TaskType.SUMMARIZATION: 0.9,
            TaskType.EXTRACTION: 0.9,
            TaskType.GENERAL: 0.85,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.VISION, ModelCapability.STRUCTURED_OUTPUT, ModelCapability.LONG_CONTEXT},
        cost_per_1k_tokens=0.00015,  # Very cheap
        avg_latency_ms=800,
        max_context_tokens=128000,
        max_output_tokens=4096,
        requires_api_key=False,
    ),
    "opencode/claude-3.5-sonnet": ModelProfile(
        name="opencode/claude-3.5-sonnet",
        provider="opencode",
        task_affinity={
            TaskType.CODING: 0.98,
            TaskType.REASONING: 0.95,
            TaskType.QUICK_ANSWER: 0.8,
            TaskType.PLANNING: 0.95,
            TaskType.SUMMARIZATION: 0.95,
            TaskType.EXTRACTION: 0.95,
            TaskType.GENERAL: 0.95,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.VISION, ModelCapability.STRUCTURED_OUTPUT, ModelCapability.LONG_CONTEXT},
        cost_per_1k_tokens=0.003,  # Still free via opencode
        avg_latency_ms=1500,
        max_context_tokens=200000,
        max_output_tokens=8192,
        requires_api_key=False,
    ),
    # Cloud models (require API keys)
    "openai/gpt-4o": ModelProfile(
        name="openai/gpt-4o",
        provider="openai",
        task_affinity={
            TaskType.CODING: 0.95,
            TaskType.REASONING: 0.9,
            TaskType.QUICK_ANSWER: 0.8,
            TaskType.PLANNING: 0.9,
            TaskType.SUMMARIZATION: 0.95,
            TaskType.EXTRACTION: 0.95,
            TaskType.GENERAL: 0.95,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.VISION, ModelCapability.STRUCTURED_OUTPUT, ModelCapability.LONG_CONTEXT},
        cost_per_1k_tokens=0.005,
        avg_latency_ms=1000,
        max_context_tokens=128000,
        max_output_tokens=4096,
        requires_api_key=True,
        fallback_models=["openai/gpt-4o-mini", "opencode/claude-3.5-sonnet"],
    ),
    "openai/gpt-4o-mini": ModelProfile(
        name="openai/gpt-4o-mini",
        provider="openai",
        task_affinity={
            TaskType.CODING: 0.8,
            TaskType.REASONING: 0.75,
            TaskType.QUICK_ANSWER: 0.95,
            TaskType.PLANNING: 0.75,
            TaskType.SUMMARIZATION: 0.9,
            TaskType.EXTRACTION: 0.9,
            TaskType.GENERAL: 0.85,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.VISION, ModelCapability.STRUCTURED_OUTPUT, ModelCapability.LONG_CONTEXT},
        cost_per_1k_tokens=0.00015,
        avg_latency_ms=500,
        max_context_tokens=128000,
        max_output_tokens=4096,
        requires_api_key=True,
        fallback_models=["opencode/gpt-4o-mini"],
    ),
    "anthropic/claude-3.5-sonnet": ModelProfile(
        name="anthropic/claude-3.5-sonnet",
        provider="anthropic",
        task_affinity={
            TaskType.CODING: 0.98,
            TaskType.REASONING: 0.95,
            TaskType.QUICK_ANSWER: 0.75,
            TaskType.PLANNING: 0.98,
            TaskType.SUMMARIZATION: 0.95,
            TaskType.EXTRACTION: 0.95,
            TaskType.GENERAL: 0.95,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.VISION, ModelCapability.STRUCTURED_OUTPUT, ModelCapability.LONG_CONTEXT},
        cost_per_1k_tokens=0.003,
        avg_latency_ms=1200,
        max_context_tokens=200000,
        max_output_tokens=8192,
        requires_api_key=True,
        fallback_models=["openai/gpt-4o", "opencode/claude-3.5-sonnet"],
    ),
    "anthropic/claude-3.5-haiku": ModelProfile(
        name="anthropic/claude-3.5-haiku",
        provider="anthropic",
        task_affinity={
            TaskType.CODING: 0.85,
            TaskType.REASONING: 0.8,
            TaskType.QUICK_ANSWER: 0.95,
            TaskType.PLANNING: 0.8,
            TaskType.SUMMARIZATION: 0.9,
            TaskType.EXTRACTION: 0.9,
            TaskType.GENERAL: 0.85,
        },
        capabilities={ModelCapability.TOOLS, ModelCapability.VISION, ModelCapability.STRUCTURED_OUTPUT, ModelCapability.LONG_CONTEXT},
        cost_per_1k_tokens=0.00025,
        avg_latency_ms=400,
        max_context_tokens=200000,
        max_output_tokens=8192,
        requires_api_key=True,
        fallback_models=["openai/gpt-4o-mini"],
    ),
}


class ModelRouter:
    """Routes tasks to appropriate models."""
    
    def __init__(
        self,
        models: dict[str, ModelProfile] | None = None,
        default_model: str = "opencode/gpt-4o-mini",
        prefer_free: bool = True,
        max_cost_per_task: float = 0.01,
        max_latency_ms: int = 5000,
    ):
        self.models = models or DEFAULT_MODELS
        self.default_model = default_model
        self.prefer_free = prefer_free
        self.max_cost_per_task = max_cost_per_task
        self.max_latency_ms = max_latency_ms
        self._availability_cache: dict[str, tuple[bool, float]] = {}  # model -> (available, timestamp)
        self._cache_ttl = 60  # seconds
    
    def detect_task_type(self, prompt: str, context: str = "") -> TaskType:
        """Heuristically detect task type from prompt."""
        prompt_lower = prompt.lower()
        context_lower = context.lower()
        combined = prompt_lower + " " + context_lower
        
        # Coding keywords
        coding_keywords = ["code", "function", "class", "api", "bug", "debug", "refactor", 
                          "implement", "script", "program", "algorithm", "database", "sql",
                          "python", "javascript", "rust", "go", "java", "c++", "react",
                          "component", "endpoint", "route", "handler", "test", "pytest"]
        if any(kw in combined for kw in coding_keywords):
            return TaskType.CODING
        
        # Planning keywords
        planning_keywords = ["plan", "strategy", "roadmap", "architecture", "design",
                            "break down", "steps", "approach", "how to", "approach"]
        if any(kw in combined for kw in planning_keywords):
            return TaskType.PLANNING
        
        # Reasoning keywords
        reasoning_keywords = ["analyze", "compare", "evaluate", "decide", "trade-off",
                             "pros and cons", "recommend", "why", "explain", "reason"]
        if any(kw in combined for kw in reasoning_keywords):
            return TaskType.REASONING
        
        # Summarization keywords
        summary_keywords = ["summarize", "summary", "tldr", "brief", "condense",
                           "key points", "highlights", "overview"]
        if any(kw in combined for kw in summary_keywords):
            return TaskType.SUMMARIZATION
        
        # Extraction keywords
        extraction_keywords = ["extract", "find", "parse", "get", "retrieve",
                              "pull out", "identify", "list all"]
        if any(kw in combined for kw in extraction_keywords):
            return TaskType.EXTRACTION
        
        # Quick answer - short prompts without complex keywords
        if len(prompt.split()) < 20 and not any(kw in combined for kw in 
            coding_keywords + planning_keywords + reasoning_keywords):
            return TaskType.QUICK_ANSWER
        
        return TaskType.GENERAL
    
    def _is_model_available(self, model_name: str) -> bool:
        """Check if a model is available (with caching)."""
        now = time.time()
        if model_name in self._availability_cache:
            available, timestamp = self._availability_cache[model_name]
            if now - timestamp < self._cache_ttl:
                return available
        
        # For now, assume all models are available
        # In production, this would check API connectivity, local model presence, etc.
        available = True
        self._availability_cache[model_name] = (available, now)
        return available
    
    def select_model(
        self,
        task_type: TaskType,
        required_capabilities: set[ModelCapability] | None = None,
        prefer_speed: bool = False,
        prefer_quality: bool = False,
    ) -> ModelProfile:
        """Select the best model for a task."""
        required_capabilities = required_capabilities or set()
        
        # Filter available models
        candidates = []
        for name, profile in self.models.items():
            if not self._is_model_available(name):
                continue
            
            # Check required capabilities
            if not required_capabilities.issubset(profile.capabilities):
                continue
            
            # Check cost constraint
            if self.prefer_free and profile.cost_per_1k_tokens > 0:
                # Still allow if it has high affinity
                if profile.score_for_task(task_type) < 0.9:
                    continue
            
            # Check latency constraint
            if profile.avg_latency_ms > self.max_latency_ms:
                if prefer_speed:
                    continue
            
            candidates.append(profile)
        
        if not candidates:
            # Fallback to default
            return self.models.get(self.default_model, list(self.models.values())[0])
        
        # Score candidates
        def score(profile: ModelProfile) -> float:
            base = profile.score_for_task(task_type)
            
            # Prefer free models
            if self.prefer_free and profile.cost_per_1k_tokens == 0:
                base += 0.1
            
            # Prefer speed
            if prefer_speed:
                base += (1 - profile.avg_latency_ms / self.max_latency_ms) * 0.1
            
            # Prefer quality
            if prefer_quality:
                base += 0.1
            
            # Prefer models with required capabilities
            if required_capabilities.issubset(profile.capabilities):
                base += 0.05
            
            return min(base, 1.0)
        
        candidates.sort(key=score, reverse=True)
        return candidates[0]
    
    def get_fallback_chain(self, model_name: str) -> list[str]:
        """Get fallback chain for a model."""
        profile = self.models.get(model_name)
        if not profile:
            return []
        return profile.fallback_models
    
    def list_models(self, task_type: TaskType | None = None) -> list[dict]:
        """List available models with their scores for a task."""
        result = []
        for name, profile in self.models.items():
            available = self._is_model_available(name)
            entry = {
                "name": name,
                "provider": profile.provider,
                "available": available,
                "capabilities": [c.value for c in profile.capabilities],
                "cost_per_1k": profile.cost_per_1k_tokens,
                "latency_ms": profile.avg_latency_ms,
                "context_tokens": profile.max_context_tokens,
            }
            if task_type:
                entry["affinity"] = profile.score_for_task(task_type)
            result.append(entry)
        return result


def create_router_from_env() -> ModelRouter:
    """Create a router configured from environment variables."""
    prefer_free = os.environ.get("AI_PREFER_FREE", "1") == "1"
    max_cost = float(os.environ.get("AI_MAX_COST_PER_TASK", "0.01"))
    max_latency = int(os.environ.get("AI_MAX_LATENCY_MS", "5000"))
    default_model = os.environ.get("AI_DEFAULT_MODEL", "opencode/gpt-4o-mini")
    
    return ModelRouter(
        default_model=default_model,
        prefer_free=prefer_free,
        max_cost_per_task=max_cost,
        max_latency_ms=max_latency,
    )


def route_generate(
    router: ModelRouter,
    prompt: str,
    system: str = "",
    context: str = "",
    task_type: TaskType | None = None,
    **kwargs
) -> str:
    """Generate using the best model for the task."""
    if task_type is None:
        task_type = router.detect_task_type(prompt, context)
    
    # Determine required capabilities from context
    required_caps = set()
    if "TOOL" in context.upper() or "MCP" in system.upper():
        required_caps.add(ModelCapability.TOOLS)
    if "PLUGIN" in context.upper():
        required_caps.add(ModelCapability.TOOLS)  # Plugins use same interface
    if "PLAN" in system.upper() or task_type == TaskType.PLANNING:
        required_caps.add(ModelCapability.STRUCTURED_OUTPUT)
    
    profile = router.select_model(task_type, required_caps)
    
    # Import the appropriate generate function
    if profile.provider == "opencode":
        from opencode_provider import generate as gen
        return gen(prompt, model=profile.name, system=system)
    elif profile.provider == "ollama":
        # Would need ollama integration
        from ai_engine import batch_generate_with_timeout
        return batch_generate_with_timeout(profile.name, prompt, 80, 0.8, 0.95, 120)
    elif profile.provider in ("openai", "anthropic"):
        # Would need cloud provider integration
        from opencode_provider import generate as gen  # Fallback to opencode
        return gen(prompt, model=profile.name, system=system)
    else:
        # Default to local
        from ai_engine import batch_generate_with_timeout
        return batch_generate_with_timeout(profile.name, prompt, 80, 0.8, 0.95, 120)


if __name__ == "__main__":
    import sys
    import json
    
    router = create_router_from_env()
    
    if len(sys.argv) < 2:
        print("Usage: model_router.py <command> [args...]")
        print("Commands:")
        print("  list [task_type]       List models with affinity scores")
        print("  select <prompt>        Select best model for prompt")
        print("  detect <prompt>        Detect task type")
        sys.exit(1)
    
    cmd = sys.argv[1]
    
    if cmd == "list":
        task_type = None
        if len(sys.argv) > 2:
            try:
                task_type = TaskType(sys.argv[2])
            except ValueError:
                pass
        models = router.list_models(task_type)
        print(json.dumps(models, indent=2))
    
    elif cmd == "select":
        prompt = " ".join(sys.argv[2:])
        task_type = router.detect_task_type(prompt)
        profile = router.select_model(task_type)
        print(f"Task type: {task_type.value}")
        print(f"Selected model: {profile.name} ({profile.provider})")
        print(f"Affinity: {profile.score_for_task(task_type):.2f}")
        print(f"Capabilities: {[c.value for c in profile.capabilities]}")
        print(f"Cost/1k: ${profile.cost_per_1k_tokens:.4f}")
        print(f"Latency: {profile.avg_latency_ms}ms")
    
    elif cmd == "detect":
        prompt = " ".join(sys.argv[2:])
        task_type = router.detect_task_type(prompt)
        print(f"Detected task type: {task_type.value}")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)