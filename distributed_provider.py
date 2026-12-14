"""Distributed P2P provider for ai-cli."""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, cast

DEFAULT_URL = "http://127.0.0.1:8080"
DEFAULT_TIMEOUT = 30


def _resolve_url(url: str | None = None) -> str:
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


def _build_prompt(system: str, history: str, prompt: str) -> str:
    parts = []
    if system:
        parts.append(f"System: {system}")
    if history and history.strip():
        parts.append(history.strip())
    parts.append(f"User: {prompt}")
    return "\n".join(parts)


def _normalise_model(model: str | None) -> str:
    name = model or ""
    if name.startswith("distributed/"):
        name = name.split("/", 1)[1]
    if name == "distributed":
        name = ""
    return name


def _post(endpoint: str, body: dict[str, Any], timeout: int) -> str:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        endpoint, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return cast(str, resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:300]
        raise RuntimeError(f"Distributed node HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Distributed node unreachable: {exc.reason}. Start one with `ai node`."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Distributed node request failed: {exc}") from exc


def _parse_response(raw: str) -> str:
    try:
        payload = cast(dict[str, Any], json.loads(raw))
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


def generate(prompt: str, model: str = "", system: str = "", history: str = "", url: str | None = None, timeout: int = DEFAULT_TIMEOUT,  # noqa: E501
             max_tokens: int = 300, temperature: float = 0.7, top_p: float = 0.95) -> str:
    """Generate text via a running distributed node (`ai node`)."""
    base = _resolve_url(url)
    endpoint = f"{base}/api/inference"
    body = {
        "prompt": prompt,
        "model": _normalise_model(model),
        "system": system or "",
        "history": history or "",
        "params": {
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": top_p,
        },
    }
    raw = _post(endpoint, body, timeout)
    return _parse_response(raw)
