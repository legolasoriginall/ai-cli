"""Distributed P2P provider for ai-cli.

Routes generation to a running ``ai node`` over HTTP. Pure stdlib (urllib),
no extra dependencies, matching the other provider modules.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT = 30


def _resolve_url(url=None):
    if url:
        return str(url).rstrip("/")
    env_url = os.environ.get("AI_DISTRIBUTED_URL")
    if env_url:
        return env_url.rstrip("/")
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from ai_config import load_config

        cfg = load_config()
        cfg_url = cfg.get("distributed_url")
        if cfg_url:
            return str(cfg_url).rstrip("/")
    except Exception:  # noqa: BLE001
        pass
    return DEFAULT_URL


def generate(
    prompt: str,
    model: str = "",
    system: str = "",
    history: str = "",
    url=None,
    timeout: int = DEFAULT_TIMEOUT,
):
    """Generate text via a running distributed node.

    Raises RuntimeError with an actionable message if the node is unreachable
    or returns an error. No silent fallback to other providers.
    """
    base = _resolve_url(url)
    endpoint = f"{base}/api/infer"

    model_name = model or ""
    if model_name.startswith("distributed/"):
        model_name = model_name.split("/", 1)[1]
    if model_name == "distributed":
        model_name = ""

    # Fold system/history into the prompt; the node's inference endpoint takes a
    # single prompt string.
    parts = []
    if system:
        parts.append(f"System: {system}")
    if history and history.strip():
        parts.append(history.strip())
    parts.append(f"User: {prompt}")
    full_prompt = "\n".join(parts)

    body = {
        "prompt": full_prompt,
        "model": model_name,
        "params": {},
    }
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:300]
        raise RuntimeError(f"Distributed node HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            "Distributed node unreachable at "
            f"{base}: {exc.reason}. Start one with `ai node`."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Distributed node request failed: {exc}. Start one with `ai node`."
        ) from exc

    try:
        payload = json.loads(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Distributed node returned invalid JSON: {exc}") from exc

    if payload.get("success") is False:
        err = payload.get("error") or "unknown error"
        raise RuntimeError(f"Distributed node error: {err}")
    if payload.get("error"):
        raise RuntimeError(f"Distributed node error: {payload['error']}")

    text = payload.get("text")
    if text is None:
        text = payload.get("generated_text", "")
    return str(text).strip() if isinstance(text, str) else str(text)