"""Smart model router for ai-cli.

`ai any` tries providers in a sensible order until one succeeds:
  1. local  (offline, private, no cost — but slow on CPU)
  2. opencode (free cloud, no key)
  3. blockrun (free cloud, no key, auto-reroute)
  4. freellmapi (free cloud, no key)

Returns the answer plus which provider/model actually served it.
Tracks lightweight local usage stats (no uploads).
"""

import json
import os
import time
from pathlib import Path

USAGE_FILE = Path(
    os.environ.get(
        "AI_USAGE_FILE",
        os.path.expanduser("~/.ai-cli/usage.json"),
    )
)

DEFAULT_ORDER = ("local", "opencode", "blockrun", "freellmapi")


def _record(provider: str, ok: bool) -> None:
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
    except (OSError, ValueError):
        data = {}
    entry = data.setdefault(provider, {"ok": 0, "fail": 0, "calls": 0})
    entry["calls"] += 1
    entry["ok" if ok else "fail"] += 1
    entry["last"] = int(time.time())
    try:
        USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        USAGE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def usage_stats() -> dict:
    try:
        return json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record(provider: str, ok: bool) -> None:
    """Public counter update, shared with free_ai auto-discovery."""
    _record(provider, ok)


def _auto_order(order: tuple) -> tuple:
    """Prepend the local provider to the live-discovered free provider order.

    Discovery never removes the local provider: it is offline, private and
    costs nothing, so it stays first when the caller did not choose an order.
    A discovery failure leaves the documented default intact.
    """
    if order != DEFAULT_ORDER or os.environ.get("AI_OFFLINE"):
        return order
    try:
        import free_ai

        discovered = tuple(p for p in free_ai.discover_order() if p in ("opencode", "blockrun", "freellmapi"))
        if discovered:
            return ("local",) + discovered
    except Exception:  # noqa: BLE001 - discovery must never break a route
        pass
    return order


def _generate_local(prompt: str, model: str, system: str) -> str:
    from ai_engine import batch_generate
    return batch_generate(model, prompt, 120, 0.8, 0.95)


def _generate_opencode(prompt: str, model: str, system: str) -> str:
    from opencode_provider import generate as oc_generate
    m = model if model.startswith("opencode/") else "opencode/hy4-flash-free"
    return oc_generate(prompt, model=m, system=system)


def _generate_blockrun(prompt: str, model: str, system: str) -> str:
    from blockrun_provider import generate as br_generate
    m = model.split("/", 1)[1] if model.startswith("blockrun/") else "nvidia/nemotron-3.5-lightning"
    return br_generate(prompt, model=m, system=system)


def _generate_freellmapi(prompt: str, model: str, system: str) -> str:
    from freellmapi_provider import generate as fl_generate
    m = model if model else "gpt-4o-mini"
    return fl_generate(prompt, model=m, system=system)


def route(
    prompt: str,
    system: str = "",
    model: str = "",
    order: tuple = DEFAULT_ORDER,
    local_model: str = "Qwen/Qwen2.5-0.5B-Instruct",
) -> dict:
    """Try providers in order; return {'answer','provider','model','tried'}."""
    errors = {}
    order = _auto_order(order)
    for provider in order:
        try:
            if provider == "local":
                answer = _generate_local(prompt, model or local_model, system)
            elif provider == "opencode":
                answer = _generate_opencode(prompt, model, system)
            elif provider == "blockrun":
                answer = _generate_blockrun(prompt, model, system)
            elif provider == "freellmapi":
                answer = _generate_freellmapi(prompt, model, system)
            else:
                continue
            if not answer or not answer.strip():
                raise RuntimeError("empty response")
            _record(provider, True)
            return {
                "answer": answer.strip(),
                "provider": provider,
                "tried": list(errors.keys()) + [provider],
            }
        except Exception as exc:  # noqa: BLE001
            _record(provider, False)
            errors[provider] = str(exc)[:200]
    return {"answer": "", "provider": "", "tried": list(errors.keys()), "errors": errors}
