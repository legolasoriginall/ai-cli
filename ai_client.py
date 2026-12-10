"""HTTP client helpers for the local ai-cli model server."""

import asyncio
import json
import os
import threading
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Iterator
from typing import Any, cast

import server_auth
from errors import AiCliError, ErrorCode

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


def _http_error_to_ai(exc: urllib.error.HTTPError) -> AiCliError:
    """Map an HTTP error response to a structured AiCliError."""
    detail = exc.read().decode("utf-8", "ignore")
    try:
        payload = json.loads(detail)
        message = payload.get("error", detail)
        code = payload.get("code", "")
    except ValueError:
        message, code = detail, ""
    err = AiCliError(f"server error {exc.code}: {str(message)[:300]}",
                     http_status=exc.code)
    if code:
        try:
            err.code = ErrorCode(code)
        except ValueError:
            pass
    return err


def generate(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = _request("/generate", data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise _http_error_to_ai(exc) from None
    if "error" in data and data.get("generated_text") is None and "status" not in data:
        # A 200 body with only error text: keep the historical RuntimeError
        # surface for non-structured servers, structured when a code exists.
        if data.get("code"):
            raise AiCliError(str(data["error"]), code=data["code"])
        raise RuntimeError(data["error"])
    return cast(str, data.get("generated_text", ""))


def generate_stream(payload: dict[str, Any]) -> Iterator[str]:
    """Yield text chunks from POST /generate/stream (NDJSON).

    Chunks arrive as the model produces them. HTTP-level failures
    (before streaming starts) raise AiCliError via _http_error_to_ai;
    a mid-stream server error line also raises AiCliError.
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = _request("/generate/stream", data=body, method="POST")
    try:
        resp = urllib.request.urlopen(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as exc:
        raise _http_error_to_ai(exc) from None
    with resp:
        for raw in resp:
            line = raw.decode("utf-8", "ignore").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            if "error" in obj:
                err = AiCliError(str(obj["error"]))
                code = obj.get("code")
                if isinstance(code, str):
                    try:
                        err.code = ErrorCode(code)
                    except ValueError:
                        pass
                raise err
            token = obj.get("token")
            if isinstance(token, str) and token:
                yield token


def embeddings(texts: list[str]) -> list[list[float]]:
    """Embed texts via POST /embeddings. Returns L2-normalized vectors."""
    body = json.dumps({"texts": texts}, ensure_ascii=False).encode("utf-8")
    request = _request("/embeddings", data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise _http_error_to_ai(exc) from None
    if "error" in data:
        err = AiCliError(str(data["error"]))
        code = data.get("code")
        if isinstance(code, str):
            try:
                err.code = ErrorCode(code)
            except ValueError:
                pass
        raise err
    return cast(list[list[float]], data.get("embeddings", []))


async def generate_async(payload: dict[str, Any]) -> str:
    """Async wrapper: the blocking HTTP call runs in a worker thread."""
    return await asyncio.to_thread(generate, payload)


async def health_async(timeout: float = 2.0) -> dict[str, Any] | None:
    return await asyncio.to_thread(health, timeout)


def _async_http_error(status: int, detail: str) -> AiCliError:
    """Map an aiohttp error response to AiCliError (mirrors _http_error_to_ai)."""
    message: Any = detail
    code: Any = ""
    try:
        payload: Any = json.loads(detail)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        message = payload.get("error", detail)
        code = payload.get("code", "")
    err = AiCliError(f"server error {status}: {str(message)[:300]}",
                     http_status=status)
    if isinstance(code, str) and code:
        try:
            err.code = ErrorCode(code)
        except ValueError:
            pass
    return err


def _token_from_stream_line(line: str) -> str | None:
    """Parse one NDJSON stream line; raise AiCliError on an error line."""
    stripped = line.strip()
    if not stripped:
        return None
    try:
        obj: Any = json.loads(stripped)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    if "error" in obj:
        err = AiCliError(str(obj["error"]))
        code = obj.get("code")
        if isinstance(code, str):
            try:
                err.code = ErrorCode(code)
            except ValueError:
                pass
        raise err
    token = obj.get("token")
    return token if isinstance(token, str) and token else None


async def _generate_stream_async_aiohttp(payload: dict[str, Any]) -> AsyncIterator[str]:
    """Stream tokens from POST /generate/stream using native aiohttp."""
    import aiohttp

    url = f"{server_url()}/generate/stream"
    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, headers=_auth_headers(),
                                timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as resp:
            if resp.status != 200:
                raise _async_http_error(resp.status, await resp.text())
            buffer = b""
            async for chunk in resp.content:
                buffer += chunk
                while b"\n" in buffer:
                    raw, buffer = buffer.split(b"\n", 1)
                    token = _token_from_stream_line(raw.decode("utf-8", "ignore"))
                    if token is not None:
                        yield token
            token = _token_from_stream_line(buffer.decode("utf-8", "ignore"))
            if token is not None:
                yield token


async def _embeddings_async_aiohttp(texts: list[str]) -> list[list[float]]:
    """Embed texts via POST /embeddings using native aiohttp."""
    import aiohttp

    url = f"{server_url()}/embeddings"
    async with aiohttp.ClientSession() as session:
        async with session.post(url, json={"texts": texts}, headers=_auth_headers(),
                                timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as resp:
            if resp.status != 200:
                raise _async_http_error(resp.status, await resp.text())
            data = cast(dict[str, Any], await resp.json())
    if "error" in data:
        err = AiCliError(str(data["error"]))
        code = data.get("code")
        if isinstance(code, str):
            try:
                err.code = ErrorCode(code)
            except ValueError:
                pass
        raise err
    return cast(list[list[float]], data.get("embeddings", []))


async def _generate_stream_async_thread(payload: dict[str, Any]) -> AsyncIterator[str]:
    """Fallback token stream: bridges the blocking generator via a queue."""
    queue: asyncio.Queue[tuple[bool, Any]] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def _run() -> None:
        try:
            for tok in generate_stream(payload):
                loop.call_soon_threadsafe(queue.put_nowait, (True, tok))
            loop.call_soon_threadsafe(queue.put_nowait, (True, None))
        except BaseException as exc:  # noqa: BLE001 - forwarded to the consumer
            loop.call_soon_threadsafe(queue.put_nowait, (False, exc))

    threading.Thread(target=_run, daemon=True).start()
    while True:
        ok, value = await queue.get()
        if not ok:
            raise value
        if value is None:
            return
        yield value


async def generate_stream_async(payload: dict[str, Any]) -> AsyncIterator[str]:
    """Async token stream: native aiohttp when available, else thread bridge."""
    try:
        import aiohttp
    except ImportError:
        async for token in _generate_stream_async_thread(payload):
            yield token
        return
    _ = aiohttp
    async for token in _generate_stream_async_aiohttp(payload):
        yield token


async def embeddings_async(texts: list[str]) -> list[list[float]]:
    try:
        import aiohttp
    except ImportError:
        return await asyncio.to_thread(embeddings, texts)
    _ = aiohttp
    return await _embeddings_async_aiohttp(texts)


def shutdown() -> bool:
    try:
        with urllib.request.urlopen(_request("/shutdown", data=b"{}", method="POST"), timeout=5):
            return True
    except Exception:  # noqa: BLE001
        return False
