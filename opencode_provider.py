"""OpenCode free-model provider for ai-cli.

Uses the locally installed `opencode` CLI in headless mode to call the
free-tier models (big-pickle, hy4-flash-free, etc.). The free lane requires
the OpenCode client, so we shell out to `opencode run --format json`.

No API key needed. No torch/transformers import needed.
"""

import json
import os
import shutil
import subprocess

DEFAULT_MODEL = "opencode/hy4-flash-free"

# All free-tier chat models listed by OpenCode (cost = 0).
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


def find_opencode() -> str | None:
    """Locate the opencode CLI binary."""
    for name in ("opencode2", "opencode"):
        path = shutil.which(name)
        if path:
            return path
    return None


def is_available() -> bool:
    return find_opencode() is not None


def list_models() -> list:
    return list(FREE_MODELS)


def _extract_text(raw: str) -> str:
    """Join all `text` parts from opencode's JSONL output."""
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
            part = event.get("part", {})
            text = part.get("text")
            if text:
                chunks.append(text)
    return "".join(chunks).strip()


def generate(
    prompt: str,
    model: str = DEFAULT_MODEL,
    system: str = "",
    history: str = "",
    timeout: int = 180,
) -> str:
    """Run a one-shot prompt against a free OpenCode model.

    Returns the model's text answer. Raises RuntimeError on failure.
    """
    binary = find_opencode()
    if not binary:
        raise RuntimeError("opencode CLI not found")
    if model not in FREE_MODELS and not model.startswith("opencode/"):
        raise RuntimeError(f"model '{model}' is not a known OpenCode free model")

    # Compose system + history + prompt into a single message.
    try:
        from ai_utils import compose_prompt
        message = compose_prompt(prompt, system=system, history=history)
    except ImportError:
        message = prompt
        if system:
            message = f"System: {system}\n{message}"

    cmd = [binary, "run", "-m", model, "--format", "json", message]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "NO_COLOR": "1", "OPENCODE_DISABLE_FREE_MODELS": ""},
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"opencode timed out after {timeout}s") from None

    text = _extract_text(result.stdout)
    if text:
        return text
    detail = (result.stderr or result.stdout or "no output").strip()[:400]
    raise RuntimeError(f"opencode returned no text: {detail}")
