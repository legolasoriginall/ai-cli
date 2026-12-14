"""BlockRun free-model provider for ai-cli.

BlockRun offers a free, OpenAI-compatible LLM API — no key, no wallet,
no signup. 8 open-source models are free. Endpoint:
https://blockrun.ai/api/v1/chat/completions

When a named model is saturated, BlockRun answers with another free model;
the returned `model` field names what actually served the request.

Pure stdlib — no extra dependencies.

NOTE (privacy): free models may use your prompts to improve the service.
Do not send sensitive data to a free model.
"""

import json
import urllib.error
import urllib.request
from typing import Any, Literal, cast, overload

API_URL = "https://blockrun.ai/api/v1/chat/completions"
DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning"

# Free open-source chat models (cost: 0). BlockRun re-routes when one is busy.
# Fetched live from /api/v1/models; this is a safe fallback.
FREE_MODELS = [
    "nvidia/nemotron-3.5-lightning",
    "nvidia/nemotron-3-super-120b",
    "nvidia/nemotron-3-ultra-550b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    "nvidia/nemotron-3.5-bolt",
    "nvidia/muse-glimmer-30b",
    "nvidia/minimax-m3.1-flash",
    "poolside/laguna-xs-2.1",
]

PROVIDER_NAME = "blockrun"
MODELS_URL = "https://blockrun.ai/api/v1/models"


def list_models(refresh: bool = False) -> list[str]:
    """Return free chat models, fetching the live catalog when possible."""
    try:
        req = urllib.request.Request(MODELS_URL)
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        items = data.get("data", [])
        free_chat = []
        for m in items:
            pricing = m.get("pricing", {}) or {}
            is_free = m.get("billing_mode") == "free" or (
                pricing.get("input", 0) == 0 and pricing.get("output", 0) == 0
            )
            cats = m.get("categories", []) or []
            if is_free and "chat" in cats and m.get("id"):
                free_chat.append(m["id"])
        if free_chat:
            return sorted(free_chat)
    except Exception:  # noqa: BLE001
        pass
    return list(FREE_MODELS)


def is_available(timeout: float = 5.0) -> bool:
    """BlockRun needs no key; just check network reachability cheaply."""
    try:
        req = urllib.request.Request(API_URL, method="POST",
                                     data=b'{"model":"nvidia/nemotron-3.5-lightning","messages":[{"role":"user","content":"hi"}]}',  # noqa: E501
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except Exception:  # noqa: BLE001
        return False


def _chat(messages: list[dict[str, str]], model: str, timeout: int) -> dict[str, Any]:
    body = json.dumps({"model": model, "messages": messages}).encode("utf-8")
    req = urllib.request.Request(
        API_URL, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return cast(dict[str, Any], json.loads(resp.read().decode("utf-8")))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:300]
        raise RuntimeError(f"BlockRun HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"BlockRun unreachable: {exc.reason}") from exc


@overload
def generate(
    prompt: str,
    model: str = DEFAULT_MODEL,
    system: str = "",
    history: str = "",
    timeout: int = 120,
    return_served: Literal[False] = False,
) -> str: ...


@overload
def generate(
    prompt: str,
    model: str = DEFAULT_MODEL,
    system: str = "",
    history: str = "",
    timeout: int = 120,
    return_served: Literal[True] = True,
) -> tuple[str, str]: ...


def generate(
    prompt: str,
    model: str = DEFAULT_MODEL,
    system: str = "",
    history: str = "",
    timeout: int = 120,
    return_served: bool = False,
) -> str | tuple[str, str]:
    """Generate text with a free BlockRun model.

    If `return_served` is True, returns (text, served_model). Otherwise text.
    `history` may contain prior 'User:/Assistant:' turns; it's folded into
    a user message for simplicity.
    """
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    user_content = prompt
    if history and history.strip():
        user_content = f"{history}\nUser: {prompt}\nAssistant:"
    messages.append({"role": "user", "content": user_content})

    data = _chat(messages, model, timeout)
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("BlockRun returned no choices")
    text: str = choices[0].get("message", {}).get("content", "").strip()
    served: str = data.get("model", model)
    if return_served:
        return text, served
    return text
