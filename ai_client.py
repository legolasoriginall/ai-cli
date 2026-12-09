"""HTTP client helpers for the local ai-cli model server."""

import json
import os
import urllib.error
import urllib.request
from typing import Any, cast

import server_auth

DEFAULT_URL = "http://127.0.0.1:8787"
TIMEOUT = 600


def _auth_headers() -> dict[str, str]:
    """Bearer token for the server, when one has been issued."""
    token = server_auth.read_existing()
    return {"Authorization": f"Bearer {token}"} if token else {}


def _request(path: str, data: bytes | None = None, method: str = "GET") -> urllib.request.Request:
    headers = {"Content-Type": "application/json", **_auth_headers()}
    return urllib.request.Request(f"{server_url()}{path}", data=data, headers=headers, method=method)


def server_url() -> str:
    """Where the local server lives.

    AI_SERVER_URL wins (full override), then AI_SERVER_PORT, then 8787 — the
    same precedence the launcher's `server_url()` uses. Without the middle
    step a non-default --port starts a server nothing can talk to.
    """
    explicit = os.environ.get("AI_SERVER_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    port = os.environ.get("AI_SERVER_PORT", "").strip() or "8787"
    return f"http://127.0.0.1:{port}"


def health(timeout: float = 2.0) -> dict[str, Any] | None:
    """Return the /health payload, or None when the server is unreachable."""
    try:
        with urllib.request.urlopen(_request("/health"), timeout=timeout) as resp:
            return cast(dict[str, Any], json.loads(resp.read().decode("utf-8")))
    except (urllib.error.URLError, OSError, ValueError):
        return None


def is_running(timeout: float = 2.0) -> bool:
    """True when the HTTP server answers at all (even while the model loads)."""
    return health(timeout) is not None


def is_ready(timeout: float = 2.0) -> bool:
    """True only when the model is loaded and /generate will succeed."""
    data = health(timeout)
    return data is not None and data.get("status") == "ok"


def generate(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = _request("/generate", data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        try:
            message = json.loads(detail).get("error", detail)
        except ValueError:
            message = detail
        raise RuntimeError(f"server error {exc.code}: {message[:300]}") from None
    if "error" in data:
        raise RuntimeError(data["error"])
    return cast(str, data.get("generated_text", ""))


def shutdown() -> bool:
    try:
        with urllib.request.urlopen(_request("/shutdown", data=b"{}", method="POST"), timeout=5):
            return True
    except Exception:  # noqa: BLE001
        return False
