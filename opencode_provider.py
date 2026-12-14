"""OpenCode free-model provider for ai-cli.

Uses the locally installed `opencode` CLI in headless mode to call the
free-tier models (big-pickle, hy4-flash-free, etc.). Free-tier chat models
require the OpenCode client, so we shell out to `opencode run --format json`.

Features:
  - Auto-detection of `opencode/*` model IDs
  - Live model catalog from https://opencode.ai/inference/v1/models (with cache)
  - Persistent OpenCode sessions for chat continuity
  - No API key, no torch/transformers import needed
"""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

DEFAULT_MODEL = "opencode/hy4-flash-free"

# Fallback list used when the live catalog is unreachable (offline / no network).
FREE_MODELS = [
    "opencode/seaglass-alpha-free",
    "opencode/tidepool-alpha-free",
    "opencode/hy4-flash-free",
    "opencode/iceman-free",
    "opencode/flint-40b-free",
    "opencode/deepseek-v4.1-flash-free",
    "opencode/nemotron-3.5-super-vl-free",
    "opencode/beam-free",
    "opencode/mimo-v2.6-flash-free",
    "opencode/nemotron-3.5-lightning-free",
    "opencode/big-pickle",
]

MODELS_API = "https://opencode.ai/inference/v1/models"
CACHE_FILE = Path(
    os.environ.get(
        "AI_OPENCODE_MODELS_CACHE",
        os.path.expanduser("~/.cache/ai-cli/opencode-models.json"),
    )
)
CACHE_TTL = 3600  # seconds


def find_opencode() -> str | None:
    for name in ("opencode2", "opencode"):
        path = shutil.which(name)
        if path:
            return path
    return None


def is_available() -> bool:
    return find_opencode() is not None


def is_opencode_model(model: str) -> bool:
    return model.startswith("opencode/")


def _load_cache() -> tuple[list[str], float]:
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return data.get("models", []), data.get("fetched", 0)
    except (OSError, ValueError):
        return [], 0.0


def _save_cache(models: list[str]) -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(
            json.dumps({"models": models, "fetched": time.time()}, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def list_models(refresh: bool = False) -> list[str]:
    """Return free models from the live catalog, falling back to the baked list."""
    cached, fetched = _load_cache()
    if not refresh and cached and time.time() - fetched < CACHE_TTL:
        return cached

    try:
        with urllib.request.urlopen(MODELS_API, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        items = data.get("data", data if isinstance(data, list) else [])
        models = []
        for item in items:
            mid = item.get("id") if isinstance(item, dict) else str(item)
            if not isinstance(mid, str):
                continue
            # Keep only free models we can route through OpenCode CLI.
            cost = item.get("cost", {}) if isinstance(item, dict) else {}
            free = (not cost) or all((c or 0) == 0 for c in cost.values() if isinstance(c, (int, float)))
            if mid.startswith("opencode/") and free:
                models.append(mid)
        if models:
            _save_cache(models)
            return models
    except Exception:  # noqa: BLE001
        pass
    return list(FREE_MODELS)


def _extract_text(raw: str) -> str:
    chunks = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "text":
            text = event.get("part", {}).get("text", "")
            if text:
                chunks.append(text)
    return "".join(chunks).strip()


def _call_opencode_once(binary: str, model: str, message: str, timeout: int, session: str = "") -> subprocess.CompletedProcess[str]:  # noqa: E501
    """Single subprocess invocation (no retry)."""
    cmd = [binary, "run", "-m", model, "--format", "json"]
    if session:
        cmd += ["--session", session, "--continue"]
    cmd.append(message)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, "NO_COLOR": "1", "OPENCODE_DISABLE_FREE_MODELS": ""},
    )


def generate(
    prompt: str,
    model: str = DEFAULT_MODEL,
    system: str = "",
    history: str = "",
    timeout: int = 180,
    session: str = "",
) -> str:
    """Generate text with a free OpenCode model, optionally continuing a session."""
    binary = find_opencode()
    if not binary:
        raise RuntimeError("opencode CLI not found")
    if not is_opencode_model(model) and model not in FREE_MODELS:
        raise RuntimeError(f"model '{model}' is not an OpenCode model")

    try:
        from ai_utils import compose_prompt
        message = compose_prompt(prompt, system=system, history=history)
    except ImportError:
        message = prompt
        if system:
            message = f"System: {system}\n{message}"

    # Apply exponential-backoff retry for transient failures.
    # OpenCode requires session IDs starting with "ses".
    sid = ""
    if session:
        sid = session if session.startswith("ses") else f"ses_{session}"
    try:
        from rate_limit import retry_with_backoff
        result = retry_with_backoff(
            lambda: _call_opencode_once(binary, model, message, timeout, sid),
            attempts=2,
            base_delay=1.0,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"opencode timed out after {timeout}s") from None

    text = _extract_text(result.stdout)
    if text:
        return text

    raw = (result.stdout or "") + (result.stderr or "")
    if "free-limit" in raw or "FreeUsageLimitError" in raw or '"status":429' in raw:
        # Try the other free models before giving up.
        for alt in FREE_MODELS:
            if alt == model:
                continue
            try:
                alt_cmd = [binary, "run", "-m", alt, "--format", "json", message]
                alt_result = subprocess.run(
                    alt_cmd, capture_output=True, text=True, timeout=timeout,
                    env={**os.environ, "NO_COLOR": "1"},
                )
                alt_text = _extract_text(alt_result.stdout)
                if alt_text:
                    print(f"[opencode] {model} hit free limit; switched to {alt}", file=sys.stderr)
                    return alt_text
            except Exception:  # noqa: BLE001
                continue
        raise RuntimeError(
            "Free usage limit reached for all tested models. "
            "Wait for reset or subscribe to OpenCode Go."
        )
    detail = raw.strip()[:400]
    raise RuntimeError(f"opencode returned no text: {detail}")
