"""freellmapi free-model provider for ai-cli.

freellmapi offers a free, OpenAI-compatible LLM API — no key, no wallet,
no signup. Endpoint: https://freellmapi.com/v1/chat/completions

Pure stdlib — no extra dependencies.

NOTE (privacy): free models may use your prompts to improve the service.
Do not send sensitive data to a free model.
"""

import json
import urllib.error
import urllib.request

API_URL = "https://freellmapi.com/v1/chat/completions"
DEFAULT_MODEL = "gpt-4o-mini"

# Free chat models (cost: 0). Fetched live from /v1/models; this is a safe
# fallback when the catalog is unreachable or not JSON.
FREE_MODELS = [
    "gpt-4o-mini",
    "gpt-3.5-turbo",
    "claude-3-haiku",
    "deepseek-chat",
    "meta-llama/Llama-3.1-8B-Instruct",
]

PROVIDER_NAME = "freellmapi"
MODELS_URL = "https://freellmapi.com/v1/models"


def list_models(refresh: bool = False) -> list:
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
    """freellmapi needs no key; just check network reachability cheaply."""
    try:
        req = urllib.request.Request(
            API_URL,
            method="POST",
            data=b'{"model":"gpt-4o-mini","messages":[{"role":"user","content":"hi"}]}',
            headers={"Content-Type": "application/json"},
        )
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
        raise RuntimeError(f"freellmapi HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"freellmapi unreachable: {exc.reason}") from exc


def generate(
    prompt: str,
    model: str = DEFAULT_MODEL,
    system: str = "",
    history: str = "",
    timeout: int = 120,
    return_served: bool = False,
):
    """Generate text with a free freellmapi model.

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
        raise RuntimeError("freellmapi returned no choices")
    text = choices[0].get("message", {}).get("content", "").strip()
    served = data.get("model", model)
    if return_served:
        return text, served
    return text
