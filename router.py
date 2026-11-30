"""Smart model router for ai-cli.

`ai any` tries providers in a sensible order until one succeeds:
  1. local  (offline, private, no cost — but slow on CPU)
  2. opencode (free cloud, no key)
  3. blockrun (free cloud, no key, auto-reroute)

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

DEFAULT_ORDER = ("local", "opencode", "blockrun")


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


def route(
    prompt: str,
    system: str = "",
    model: str = "",
    order: tuple = DEFAULT_ORDER,
    local_model: str = "Qwen/Qwen2.5-0.5B-Instruct",
) -> dict:
    """Try providers in order; return {'answer','provider','model','tried'}."""
    errors = {}
    for provider in order:
        try:
            if provider == "local":
                answer = _generate_local(prompt, model or local_model, system)
            elif provider == "opencode":
                answer = _generate_opencode(prompt, model, system)
            elif provider == "blockrun":
                answer = _generate_blockrun(prompt, model, system)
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
