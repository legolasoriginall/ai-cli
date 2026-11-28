"""HTTP client helpers for the local ai-cli model server."""

import json
import os
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8787"
TIMEOUT = 600


def server_url() -> str:
    return os.environ.get("AI_SERVER_URL", DEFAULT_URL).rstrip("/")


def is_running(timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"{server_url()}/health", timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def generate(payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{server_url()}/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "error" in data:
        raise RuntimeError(data["error"])
    return data.get("generated_text", "")


def shutdown() -> bool:
    try:
        request = urllib.request.Request(
            f"{server_url()}/shutdown", data=b"{}", method="POST"
        )
        with urllib.request.urlopen(request, timeout=5):
            return True
    except Exception:  # noqa: BLE001
        return False
