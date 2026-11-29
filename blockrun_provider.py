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

API_URL = "https://blockrun.ai/api/v1/chat/completions"
DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning"

# Free open-source models (cost: 0). BlockRun re-routes when one is busy.
FREE_MODELS = [
    "nvidia/nemotron-3.5-lightning",
    "nvidia/nemotron-3-super-120b",
    "nvidia/nemotron-3-ultra-550b",
    "nvidia/nemotron-3-nano-omni",
    "nvidia/nemotron-3.5-super-120b",
    "meta/muse-glimmer-30b",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
]

PROVIDER_NAME = "blockrun"


def list_models() -> list:
    return list(FREE_MODELS)


def is_available(timeout: float = 5.0) -> bool:
    """BlockRun needs no key; just check network reachability cheaply."""
    try:
        req = urllib.request.Request(API_URL, method="POST",
                                     data=b'{"model":"nvidia/nemotron-3.5-lightning","messages":[{"role":"user","content":"hi"}]}',
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except Exception:  # noqa: BLE001
        return False


def _chat(messages: list, model: str, timeout: int) -> dict:
    body = json.dumps({"model": model, "messages": messages}).encode("utf-8")
    req = urllib.request.Request(
        API_URL, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:300]
        raise RuntimeError(f"BlockRun HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"BlockRun unreachable: {exc.reason}") from exc


def generate(
    prompt: str,
    model: str = DEFAULT_MODEL,
    system: str = "",
    history: str = "",
    timeout: int = 120,
    return_served: bool = False,
):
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
    text = choices[0].get("message", {}).get("content", "").strip()
    served = data.get("model", model)
    if return_served:
        return text, served
    return text
