#!/usr/bin/env python3
"""Persistent model server for ai-cli.

Loads the Hugging Face model once and serves generation requests over a
local HTTP API. Removes the multi-minute model reload on every agent step.
Binds only to 127.0.0.1 by default.

Features:
  - Real chat templating (same code path as the CLI, no drift)
  - LRU response cache for identical prompts (saves CPU and battery)
  - Request coalescing: concurrent identical /generate calls share one generation
  - Opt-in semantic cache (AI_SEMANTIC_CACHE=1) for near-duplicate prompts
  - Thread-safe generation serialization
  - Graceful shutdown + warmup on startup
  - PID file so `ai stop` also works when the server is wedged
  - Structured errors: every error body carries a stable ``code``
    (see errors.py), e.g. {"error": ..., "code": "rate_limited"}
  - Per-IP rate limiting (AI_RATE_LIMIT_MAX per AI_RATE_LIMIT_WINDOW seconds)
  - Optional asyncio mode (--async): /health stays responsive during a
    generation because the blocking model call runs in a worker thread

Endpoints:
  GET  /health       -> server/model/cache status
  GET  /cache        -> cache statistics
  POST /cache/clear  -> clear the response cache
  POST /generate     -> {"prompt": ..., "max_new_tokens": ..., ...}
  POST /generate/batch -> {"prompts": [...], ...} (max 32)
  POST /generate/stream -> NDJSON token stream: {"token": ...} lines, then {"done": true}
  POST /embeddings   -> {"texts": [...]} returns L2-normalized vectors
  POST /shutdown     -> stop the server
"""

import argparse
import asyncio
import hashlib
import json
import logging
import math
import os
import signal
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import server_auth
from ai_engine import (
    DEFAULT_MODEL,
    DEFAULT_TEMPERATURE,
    embed_texts,
    generate_reply,
    load_model,
)
from ai_utils import extract_bash_command
from cache_utils import LRUCache, TokenCache
from errors import (
    AiCliError,
    AuthError,
    BadRequestError,
    ErrorCode,
    ForbiddenError,
    GenerationError,
    ModelLoadError,
    ModelNotReadyError,
    NotFoundError,
    RateLimitError,
    RequestTooLargeError,
    classify,
)

PID_FILE = Path(os.environ.get("AI_SERVER_PID", os.path.expanduser("~/.cache/ai-cli/server.pid")))

# Shared secret required on every request. Empty disables the check, which is
# only allowed when explicitly opted into (see --no-auth).
SERVER_TOKEN = ""

# Module logger
LOGGER = logging.getLogger(__name__)

# Requests larger than this are refused: /generate payloads are prompts, not
# uploads, and an unbounded body is a trivial memory-exhaustion vector.
MAX_BODY_BYTES = int(os.environ.get("AI_MAX_BODY_BYTES", str(2 * 1024 * 1024)))

# Rate limiting: max requests per window per client IP
RATE_LIMIT_WINDOW = int(os.environ.get("AI_RATE_LIMIT_WINDOW", "60"))  # seconds
RATE_LIMIT_MAX_REQUESTS = int(os.environ.get("AI_RATE_LIMIT_MAX", "100"))  # requests per window
RATE_LIMIT_ENABLED = os.environ.get("AI_RATE_LIMIT", "1").lower() in ("1", "true", "yes")

# Token-prefix cache: tokenize static prompt prefixes only once. Safe and
# effective on CPU where tokenization itself costs measurable time.
TOKEN_CACHE = TokenCache(int(os.environ.get("AI_TOKEN_CACHE_SIZE", "64")))

MODEL = None
MODEL_ID = ""
STARTUP_ERROR = ""
# A single model instance is not thread-safe: serialize generation requests.
GENERATION_LOCK = threading.Lock()
# LRU cache: identical prompts get an instant answer with zero CPU.
CACHE = LRUCache[str, str](int(os.environ.get("AI_CACHE_SIZE", "128")))
# Per-text embedding cache: repeated texts skip the encoder entirely.
EMBED_CACHE = LRUCache[str, list[float]](int(os.environ.get("AI_EMBED_CACHE_SIZE", "512")))
# In-flight generation registry for request coalescing: cache key ->
# {"event": threading.Event, "answer": str | None, "error": BaseException | None}.
# The first request for a key (leader) generates; concurrent identical
# requests (followers) wait on the event and reuse the leader's outcome.
_INFLIGHT: dict[str, dict[str, Any]] = {}
_INFLIGHT_LOCK = threading.Lock()

# Rate limit tracking: IP -> list of request timestamps
_rate_limit_buckets: dict[str, list[float]] = defaultdict(list)
_rate_limit_lock = threading.Lock()


_last_rate_limit_sweep = 0.0


def _prune_stale_buckets(now: float) -> None:
    """Drop IPs with no request inside the window. Caller holds the lock.

    Without this the dict grows by one entry per client IP forever, even
    though every bucket conceptually expires after RATE_LIMIT_WINDOW.
    Sweeps at most once per window.
    """
    global _last_rate_limit_sweep
    if now - _last_rate_limit_sweep < RATE_LIMIT_WINDOW:
        return
    _last_rate_limit_sweep = now
    cutoff = now - RATE_LIMIT_WINDOW
    stale = [ip for ip, bucket in _rate_limit_buckets.items()
             if not bucket or bucket[-1] < cutoff]
    for ip in stale:
        del _rate_limit_buckets[ip]


def rate_limit_allows(client_ip: str) -> bool:
    """Shared token-window check for the sync and async handlers."""
    if not RATE_LIMIT_ENABLED:
        return True
    now = time.time()
    with _rate_limit_lock:
        _prune_stale_buckets(now)
        bucket = _rate_limit_buckets.setdefault(client_ip, [])
        cutoff = now - RATE_LIMIT_WINDOW
        while bucket and bucket[0] < cutoff:
            bucket.pop(0)
        if len(bucket) >= RATE_LIMIT_MAX_REQUESTS:
            return False
        bucket.append(now)
    return True


def _model_ready_error() -> AiCliError:
    if STARTUP_ERROR:
        return ModelLoadError(STARTUP_ERROR or "model failed to load")
    return ModelNotReadyError("model still loading", hint="retry once /health reports ok")


def cached_encode(tokenizer: Any, text: str) -> Any:
    key = str(hash(text))
    return TOKEN_CACHE.get_or_encode(key, tokenizer, text)


def _safe_int(value: Any, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return default


# Opt-in semantic cache (default OFF): near-duplicate prompts reuse an
# answer when their embedding cosine similarity clears the threshold.
# Storage is partitioned by the non-prompt generation parameters, so
# temperature/top_p/max_tokens/command_only/system/history still matter.
SEMANTIC_CACHE_ENABLED = os.environ.get("AI_SEMANTIC_CACHE", "").lower() in ("1", "true", "yes")
SEMANTIC_CACHE_THRESHOLD = _safe_float(os.environ.get("AI_SEMANTIC_THRESHOLD"), 0.99)
SEMANTIC_CACHE = LRUCache[str, tuple[list[float], str]](128)
# Semantic-cache observability: a lookup counts as a hit only when it
# returns a stored answer, and as a miss only when embedding succeeded
# but nothing cleared the threshold. Disabled/empty/embed-failure
# lookups count as neither.
_SEMANTIC_STATS_LOCK = threading.Lock()
_semantic_hits = 0
_semantic_misses = 0


def _record_semantic_hit() -> None:
    global _semantic_hits
    with _SEMANTIC_STATS_LOCK:
        _semantic_hits += 1


def _record_semantic_miss() -> None:
    global _semantic_misses
    with _SEMANTIC_STATS_LOCK:
        _semantic_misses += 1


def _cache_stats_payload() -> dict[str, Any]:
    """Exact-cache stats plus semantic-cache and embedding-cache sections."""
    with _SEMANTIC_STATS_LOCK:
        hits, misses = _semantic_hits, _semantic_misses
    payload: dict[str, Any] = dict(CACHE.stats())
    payload["semantic"] = {
        "enabled": SEMANTIC_CACHE_ENABLED,
        "hits": hits,
        "misses": misses,
        "size": len(SEMANTIC_CACHE),
    }
    payload["embeddings"] = EMBED_CACHE.stats()
    return payload


def make_cache_key(data: dict[str, Any]) -> str:
    """Stable key for a generation request. Never raises on bad types:
    garbage numbers fall back to the defaults (instead of dropping the
    connection thread before any 400 could be sent)."""
    relevant = {
        "model": MODEL_ID,
        "prompt": data.get("prompt", ""),
        "system": data.get("system", ""),
        "history": data.get("history", ""),
        "command_only": bool(data.get("command_only")),
        "max_new_tokens": _safe_int(data.get("max_new_tokens", 150), 150),
        "temperature": _safe_float(data.get("temperature", DEFAULT_TEMPERATURE), DEFAULT_TEMPERATURE),
        "top_p": _safe_float(data.get("top_p", 0.95), 0.95),
    }
    return json.dumps(relevant, sort_keys=True, ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    server_version = "ai-cli-server"
    timeout = 600  # don't drop long generations on slow CPUs

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep logs quiet on mobile; only errors matter.
        if "POST" in fmt and "404" in (args[1] if len(args) > 1 else ""):
            LOGGER.debug("[server] " + (fmt % args))

    def _send_error(self, err: AiCliError, **extra: Any) -> None:
        self._send(err.http_status, {**err.to_dict(), **extra})

    def _check_rate_limit(self) -> bool:
        """Check if the client IP has exceeded the rate limit. Returns True if allowed."""
        client_ip: str = self.client_address[0] if self.client_address else "unknown"
        if not rate_limit_allows(client_ip):
            self._send_error(RateLimitError("rate limit exceeded",
                                            hint=f"max {RATE_LIMIT_MAX_REQUESTS} requests per {RATE_LIMIT_WINDOW}s"))
            return False
        return True

    def _authorized(self) -> bool:
        """Check Host (rebinding) and the bearer token before doing any work."""
        host_header: str = self.headers.get("Host", "")
        if not server_auth.host_allowed(host_header):
            self._send_error(ForbiddenError("invalid Host header"))
            return False
        if not SERVER_TOKEN:
            return True
        provided = server_auth.bearer_from_header(self.headers.get("Authorization", ""))
        if not server_auth.token_matches(SERVER_TOKEN, provided):
            self._send_error(AuthError("missing or invalid token"))
            return False
        return True

    def _send(self, code: int, payload: Any) -> None:
        body: bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # Client closed the connection early (e.g. piping to `head`).
            pass

    def do_GET(self) -> None:
        if not self._check_rate_limit():
            return
        if not self._authorized():
            return
        if self.path == "/health":
            ready = MODEL is not None
            payload: dict[str, Any] = {
                "status": "ok" if ready else ("error" if STARTUP_ERROR else "loading"),
                "model": MODEL_ID,
                "error": STARTUP_ERROR,
                "cache_size": len(CACHE),
                "pid": os.getpid(),
            }
            if not ready:
                payload["code"] = _model_ready_error().code.value
            self._send(200 if ready else 503, payload)
        elif self.path == "/cache":
            self._send(200, _cache_stats_payload())
        else:
            self._send_error(NotFoundError("not found"))

    def do_POST(self) -> None:
        if not self._check_rate_limit():
            return
        if not self._authorized():
            return

        if self.path == "/shutdown":
            self._send(200, {"status": "shutting down"})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        try:
            length: int = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_error(BadRequestError("invalid Content-Length"))
            return
        if length < 0 or length > MAX_BODY_BYTES:
            self._send_error(RequestTooLargeError(
                "request body too large",
                context={"max_bytes": MAX_BODY_BYTES, "got": length}))
            return
        try:
            data: dict[str, Any] = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:  # noqa: BLE001
            self._send_error(BadRequestError(f"bad request: {exc}"))
            return
        if not isinstance(data, dict):
            self._send_error(BadRequestError("payload must be a JSON object"))
            return

        if MODEL is None:
            self._send_error(_model_ready_error(), detail=STARTUP_ERROR)
            return

        if self.path == "/generate/batch":
            self._handle_batch_generate(data)
            return

        if self.path == "/generate/stream":
            self._handle_stream_generate(data)
            return

        if self.path == "/embeddings":
            self._handle_embeddings(data)
            return

        if self.path != "/generate":
            self._send_error(NotFoundError("not found"))
            return

        key = make_cache_key(data)
        cached = CACHE.get(key)
        if cached is not None:
            self._send(200, {"model": MODEL_ID, "generated_text": cached, "cached": True})
            return

        try:
            answer, semantic_hit = _generate_via_caches(MODEL, data, key)
        except Exception as exc:  # noqa: BLE001
            classified = classify(exc)
            self._send_error(GenerationError(
                f"generation failed: {classified.message}",
                context={"cause_code": classified.code.value}))
            return

        payload: dict[str, Any] = {"model": MODEL_ID, "generated_text": answer,
                                   "cached": semantic_hit}
        if semantic_hit:
            payload["semantic"] = True
        self._send(200, payload)

    def _handle_batch_generate(self, data: dict[str, Any]) -> None:
        """Handle batch generation request."""
        if MODEL is None:
            self._send_error(_model_ready_error(), detail=STARTUP_ERROR)
            return

        prompts = data.get("prompts")
        if not isinstance(prompts, list) or not prompts:
            self._send_error(BadRequestError("prompts must be a non-empty list"))
            return

        if len(prompts) > 32:
            self._send_error(BadRequestError(
                "maximum 32 prompts per batch", context={"max": 32, "got": len(prompts)}))
            return

        results = generate_batch(
            MODEL,
            prompts,
            _safe_int(data.get("max_new_tokens", 150), 150),
            _safe_float(data.get("temperature", DEFAULT_TEMPERATURE), DEFAULT_TEMPERATURE),
            _safe_float(data.get("top_p", 0.95), 0.95),
        )

        self._send(200, {
            "model": MODEL_ID,
            "results": results,
        })

    def _send_stream_headers(self) -> None:
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_stream_line(self, payload: dict[str, Any]) -> None:
        body: bytes = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle_stream_generate(self, data: dict[str, Any]) -> None:
        """Stream generation as NDJSON: {"token": ...} lines, then a done line.

        Failures before generation use the normal JSON error shape (they
        happen in do_POST before this runs); a failure mid-generation is
        reported as a final {"error": ..., "code": ...} line because the
        200 headers are already sent. command_only streams the extracted
        command as a single chunk (see _generate_one).
        """
        key = make_cache_key(data)
        cached = CACHE.get(key)
        self._send_stream_headers()
        if cached is not None:
            self._send_stream_line({"token": cached})
            self._send_stream_line({"done": True, "cached": True, "model": MODEL_ID})
            return

        def _cb(token: str) -> None:
            self._send_stream_line({"token": token})

        try:
            answer = _generate_one(MODEL, data, stream=_cb)
        except Exception as exc:  # noqa: BLE001
            classified = classify(exc)
            self._send_stream_line({"error": classified.message, "code": classified.code.value})
            return
        CACHE.set(key, answer)
        self._send_stream_line({"done": True, "cached": False, "model": MODEL_ID})

    def _handle_embeddings(self, data: dict[str, Any]) -> None:
        texts, err = _validate_embedding_texts(data)
        if err is not None:
            self._send_error(err)
            return
        try:
            vectors = _embed_texts_locked(MODEL, texts)
        except Exception as exc:  # noqa: BLE001
            classified = classify(exc)
            self._send_error(GenerationError(
                f"embeddings failed: {classified.message}",
                context={"cause_code": classified.code.value}))
            return
        self._send(200, {"model": MODEL_ID, "embeddings": vectors, "count": len(vectors)})


def _generate_one(model: Any, data: dict[str, Any], *, max_new_tokens: int = 150,
                  temperature: float = DEFAULT_TEMPERATURE, top_p: float = 0.95,
                  stream: Callable[[str], None] | None = None) -> str:
    """One generation under the lock, with command extraction. Raises on failure.

    With ``stream``, chunks are reported as produced; for
    ``command_only`` the extracted command is reported as a single
    chunk after generation (raw model text is never streamed).
    """
    with GENERATION_LOCK:
        if data.get("command_only"):
            answer = generate_reply(
                model,
                data.get("prompt", ""),
                system=data.get("system", ""),
                history=data.get("history", ""),
                max_new_tokens=_safe_int(data.get("max_new_tokens", max_new_tokens), max_new_tokens),
                temperature=_safe_float(data.get("temperature", temperature), temperature),
                top_p=_safe_float(data.get("top_p", top_p), top_p),
                command_only=True,
            )
            answer = extract_bash_command(answer)
            if stream is not None:
                stream(answer)
            return answer
        return generate_reply(
            model,
            data.get("prompt", ""),
            system=data.get("system", ""),
            history=data.get("history", ""),
            max_new_tokens=_safe_int(data.get("max_new_tokens", max_new_tokens), max_new_tokens),
            temperature=_safe_float(data.get("temperature", temperature), temperature),
            top_p=_safe_float(data.get("top_p", top_p), top_p),
            command_only=False,
            stream=stream,
        )


def _validate_embedding_texts(data: dict[str, Any]) -> tuple[list[str], AiCliError | None]:
    """Validate an /embeddings payload. Returns (texts, None) or ([], error)."""
    texts = data.get("texts")
    if not isinstance(texts, list) or not texts:
        return [], BadRequestError("texts must be a non-empty list of strings")
    if len(texts) > 256:
        return [], BadRequestError("maximum 256 texts per embeddings request",
                                   context={"max": 256, "got": len(texts)})
    if not all(isinstance(t, str) for t in texts):
        return [], BadRequestError("every text must be a string")
    return texts, None


def _embed_texts_locked(model: Any, texts: list[str]) -> list[list[float]]:
    """Embed under the generation lock, with a per-text LRU cache.

    Only unique cache misses go to the encoder (one batched call);
    hits and duplicates assemble from the cache/local map in order.
    """
    with GENERATION_LOCK:
        resolved: dict[str, list[float]] = {}
        misses: list[str] = []
        seen: set[str] = set()
        for text in texts:
            if text in EMBED_CACHE:
                vector = EMBED_CACHE.get(text)
                if vector is not None:
                    resolved[text] = vector
                    continue
            if text not in seen:
                seen.add(text)
                misses.append(text)
        if misses:
            for text, vector in zip(misses, embed_texts(model, misses)):
                resolved[text] = vector
                EMBED_CACHE.set(text, vector)
        return [resolved[text] for text in texts]


def _semantic_prompt(data: dict[str, Any]) -> str:
    raw = data.get("prompt", "")
    return raw if isinstance(raw, str) else str(raw)


def _semantic_cache_key(data: dict[str, Any], prompt: str) -> str:
    params_key = make_cache_key({**data, "prompt": ""})
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    return f"{params_key}\n{digest}"


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Pure-python cosine similarity; zero/mismatched vectors give 0.0."""
    if not a or len(a) != len(b):
        return 0.0
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (norm_a * norm_b)


def _semantic_lookup(model: Any, data: dict[str, Any]) -> str | None:
    """Best stored answer for a near-duplicate prompt, or None.

    Only consulted on an exact-cache miss and only when enabled.
    Any embedding failure falls through to normal generation.
    """
    if not SEMANTIC_CACHE_ENABLED:
        return None
    try:
        prompt = _semantic_prompt(data)
        if not prompt:
            return None
        vector = _embed_texts_locked(model, [prompt])[0]
    except Exception:  # noqa: BLE001 - semantic cache is best-effort
        return None
    prefix = make_cache_key({**data, "prompt": ""}) + "\n"
    best_similarity = float("-inf")
    best_answer: str | None = None
    for stored_key, (stored_vector, stored_answer) in SEMANTIC_CACHE.items():
        if not stored_key.startswith(prefix):
            continue
        similarity = _cosine_similarity(vector, stored_vector)
        if similarity > best_similarity:
            best_similarity = similarity
            best_answer = stored_answer
    if best_answer is not None and best_similarity >= SEMANTIC_CACHE_THRESHOLD:
        _record_semantic_hit()
        return best_answer
    _record_semantic_miss()
    return None


def _semantic_store(model: Any, data: dict[str, Any], answer: str) -> None:
    """Store a generated answer for semantic reuse. Failures are swallowed."""
    if not SEMANTIC_CACHE_ENABLED:
        return
    try:
        prompt = _semantic_prompt(data)
        if not prompt:
            return
        vector = _embed_texts_locked(model, [prompt])[0]
        SEMANTIC_CACHE.set(_semantic_cache_key(data, prompt), (vector, answer))
    except Exception:  # noqa: BLE001 - semantic cache is best-effort
        return


def _generate_coalesced(key: str, produce: Callable[[], str]) -> str:
    """Share one generation between concurrent identical requests.

    The leader runs ``produce``; followers wait on the event and reuse
    its answer (or re-raise its exception). The registry entry is
    always removed when the leader finishes.
    """
    with _INFLIGHT_LOCK:
        existing = _INFLIGHT.get(key)
        if existing is not None:
            entry = existing
            leader = False
        else:
            entry = {"event": threading.Event(), "answer": None, "error": None}
            _INFLIGHT[key] = entry
            leader = True
    if not leader:
        entry["event"].wait()
        if entry["error"] is not None:
            raise entry["error"]
        answer = entry["answer"]
        return answer if isinstance(answer, str) else ""
    try:
        result = produce()
        entry["answer"] = result
        return result
    except BaseException as exc:
        entry["error"] = exc
        raise
    finally:
        entry["event"].set()
        with _INFLIGHT_LOCK:
            if _INFLIGHT.get(key) is entry:
                del _INFLIGHT[key]


def _generate_via_caches(model: Any, data: dict[str, Any], key: str) -> tuple[str, bool]:
    """Generate after an exact-cache miss. Returns (answer, semantic_hit).

    Order: semantic lookup (opt-in), then coalesced generation. The
    leader populates the exact cache (and semantic store) inside the
    coalesced produce step, before followers are released.
    """
    semantic = _semantic_lookup(model, data)
    if semantic is not None:
        CACHE.set(key, semantic)
        return semantic, True

    def _produce() -> str:
        answer = _generate_one(model, data)
        CACHE.set(key, answer)
        _semantic_store(model, data, answer)
        return answer

    return _generate_coalesced(key, _produce), False


def generate_batch(model: Any, prompts: list[dict[str, Any]], max_new_tokens: int, temperature: float, top_p: float) -> list[dict[str, Any]]:  # noqa: E501
    """Generate multiple prompts sequentially. One failure never sinks the batch."""
    results: list[dict[str, Any]] = []
    for prompt_data in prompts:
        if not isinstance(prompt_data, dict):
            results.append({"generated_text": "", "error": "prompt must be an object",
                            "code": ErrorCode.BAD_REQUEST.value})
            continue
        try:
            answer = _generate_one(model, prompt_data, max_new_tokens=max_new_tokens,
                                   temperature=temperature, top_p=top_p)
            results.append({"generated_text": answer, "error": None})
        except Exception as exc:  # noqa: BLE001
            classified = classify(exc)
            results.append({"generated_text": "", "error": classified.message,
                            "code": classified.code.value})
    return results


async def generate_async(model: Any, data: dict[str, Any], **defaults: Any) -> str:
    """Async one-shot generation: the blocking model call runs in a worker
    thread, so the event loop stays responsive for /health while generating."""
    return await asyncio.to_thread(_generate_one, model, data, **defaults)


async def generate_batch_async(model: Any, prompts: list[dict[str, Any]], max_new_tokens: int = 150,
                               temperature: float = DEFAULT_TEMPERATURE,
                               top_p: float = 0.95) -> list[dict[str, Any]]:
    """Async batch generation (worker thread; model calls stay serialized)."""
    return await asyncio.to_thread(
        generate_batch, model, prompts, max_new_tokens, temperature, top_p)


async def load_model_asyncio(model_id: str) -> None:
    """Load the model without blocking the event loop (unlike the thread loader)."""
    global MODEL, STARTUP_ERROR
    try:
        MODEL = await asyncio.to_thread(load_model, model_id)
        STARTUP_ERROR = ""
        await asyncio.to_thread(warmup, MODEL)
    except SystemExit:
        STARTUP_ERROR = f"failed to load {model_id}"
        raise ModelLoadError(STARTUP_ERROR) from None
    except Exception as exc:
        STARTUP_ERROR = str(exc)[:400]
        raise ModelLoadError(STARTUP_ERROR) from exc


_REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden",
            404: "Not Found", 413: "Payload Too Large", 429: "Too Many Requests",
            500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable"}


def _async_write(writer: asyncio.StreamWriter, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    reason = _REASONS.get(status, "OK")
    writer.write(
        f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)


def _async_authorized(headers: dict[str, str]) -> AiCliError | None:
    if not server_auth.host_allowed(headers.get("host", "")):
        return ForbiddenError("invalid Host header")
    if not SERVER_TOKEN:
        return None
    provided = server_auth.bearer_from_header(headers.get("authorization", ""))
    if not server_auth.token_matches(SERVER_TOKEN, provided):
        return AuthError("missing or invalid token")
    return None


_ASYNC_SERVER: asyncio.Server | None = None


async def _read_request_head(reader: asyncio.StreamReader) -> tuple[str, str, dict[str, str]] | None:
    """Return (method, path, headers) or None on EOF; raise AiCliError on junk."""
    request_line = await asyncio.wait_for(reader.readline(), timeout=10)
    if not request_line:
        return None
    parts = request_line.decode("iso-8859-1").split()
    if len(parts) < 2:
        raise BadRequestError("malformed request line")
    headers: dict[str, str] = {}
    while True:
        line = await reader.readline()
        if line in (b"\r\n", b"\n", b""):
            break
        name, _, value = line.decode("iso-8859-1").partition(":")
        headers[name.strip().lower()] = value.strip()
    return parts[0].upper(), parts[1].split("?", 1)[0], headers


async def _read_json_body(reader: asyncio.StreamReader, headers: dict[str, str]) -> dict[str, Any]:
    try:
        length = int(headers.get("content-length", "0"))
    except ValueError:
        raise BadRequestError("invalid Content-Length") from None
    if length < 0 or length > MAX_BODY_BYTES:
        raise RequestTooLargeError("request body too large",
                                   context={"max_bytes": MAX_BODY_BYTES})
    body = await reader.readexactly(length) if length else b"{}"
    try:
        data = json.loads(body or b"{}")
    except Exception as exc:
        raise BadRequestError(f"bad request: {exc}") from exc
    if not isinstance(data, dict):
        raise BadRequestError("payload must be a JSON object")
    return data


def _async_write_stream_headers(writer: asyncio.StreamWriter) -> None:
    writer.write(
        b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson; charset=utf-8\r\n"
        b"Cache-Control: no-cache\r\nConnection: close\r\n\r\n")


def _async_write_line(writer: asyncio.StreamWriter, payload: dict[str, Any]) -> None:
    writer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))


async def _async_stream_generate(model: Any, data: dict[str, Any], writer: asyncio.StreamWriter) -> None:
    """Async NDJSON streaming mirror of Handler._handle_stream_generate."""
    key = make_cache_key(data)
    cached = CACHE.get(key)
    _async_write_stream_headers(writer)
    if cached is not None:
        _async_write_line(writer, {"token": cached})
        _async_write_line(writer, {"done": True, "cached": True, "model": MODEL_ID})
        await writer.drain()
        return
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str | None] = asyncio.Queue()

    def _cb(token: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, token)

    async def _run() -> str:
        return await asyncio.to_thread(_generate_one, model, data, stream=_cb)

    task = asyncio.ensure_future(_run())
    task.add_done_callback(lambda _t: loop.call_soon_threadsafe(queue.put_nowait, None))
    try:
        while True:
            token = await queue.get()
            if token is None:
                break
            _async_write_line(writer, {"token": token})
            await writer.drain()
        answer = task.result()
    except Exception as exc:  # noqa: BLE001
        classified = classify(exc)
        _async_write_line(writer, {"error": classified.message, "code": classified.code.value})
        await writer.drain()
        return
    CACHE.set(key, answer)
    _async_write_line(writer, {"done": True, "cached": False, "model": MODEL_ID})
    await writer.drain()


async def _async_generate(path: str, data: dict[str, Any], writer: asyncio.StreamWriter) -> None:
    if MODEL is None:
        err = _model_ready_error()
        _async_write(writer, err.http_status, {**err.to_dict(), "detail": STARTUP_ERROR})
        return
    if path == "/generate/batch":
        prompts = data.get("prompts")
        if not isinstance(prompts, list) or not prompts or len(prompts) > 32:
            _async_write(writer, 400, BadRequestError(
                "prompts must be a non-empty list of at most 32").to_dict())
            return
        results = await generate_batch_async(
            MODEL, prompts, _safe_int(data.get("max_new_tokens", 150), 150),
            _safe_float(data.get("temperature", DEFAULT_TEMPERATURE), DEFAULT_TEMPERATURE),
            _safe_float(data.get("top_p", 0.95), 0.95))
        _async_write(writer, 200, {"model": MODEL_ID, "results": results})
        return
    key = make_cache_key(data)
    cached = CACHE.get(key)
    if cached is not None:
        _async_write(writer, 200, {"model": MODEL_ID, "generated_text": cached, "cached": True})
        return
    try:
        answer, semantic_hit = await asyncio.to_thread(_generate_via_caches, MODEL, data, key)
    except Exception as exc:  # noqa: BLE001
        classified = classify(exc)
        _async_write(writer, 500, GenerationError(
            f"generation failed: {classified.message}").to_dict())
        return
    payload: dict[str, Any] = {"model": MODEL_ID, "generated_text": answer,
                               "cached": semantic_hit}
    if semantic_hit:
        payload["semantic"] = True
    _async_write(writer, 200, payload)


async def _async_embeddings(data: dict[str, Any], writer: asyncio.StreamWriter) -> None:
    if MODEL is None:
        err = _model_ready_error()
        _async_write(writer, err.http_status, {**err.to_dict(), "detail": STARTUP_ERROR})
        return
    texts, emb_err = _validate_embedding_texts(data)
    if emb_err is not None:
        _async_write(writer, emb_err.http_status, emb_err.to_dict())
        return
    try:
        vectors = await asyncio.to_thread(_embed_texts_locked, MODEL, texts)
    except Exception as exc:  # noqa: BLE001
        classified = classify(exc)
        _async_write(writer, 500, GenerationError(
            f"embeddings failed: {classified.message}").to_dict())
        return
    _async_write(writer, 200, {"model": MODEL_ID, "embeddings": vectors, "count": len(vectors)})


async def _async_dispatch(method: str, path: str, headers: dict[str, str], reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:  # noqa: E501
    peer = writer.get_extra_info("peername") or ("unknown", 0)
    if not rate_limit_allows(str(peer[0])):
        _async_write(writer, 429, RateLimitError("rate limit exceeded").to_dict())
        return
    auth_err = _async_authorized(headers)
    if auth_err is not None:
        _async_write(writer, auth_err.http_status, auth_err.to_dict())
        return
    data = await _read_json_body(reader, headers) if method == "POST" else {}

    if method == "GET" and path == "/health":
        ready = MODEL is not None
        payload: dict[str, Any] = {
            "status": "ok" if ready else ("error" if STARTUP_ERROR else "loading"),
            "model": MODEL_ID, "error": STARTUP_ERROR,
            "cache_size": len(CACHE), "pid": os.getpid(), "async": True,
        }
        if not ready:
            payload["code"] = _model_ready_error().code.value
        _async_write(writer, 200 if ready else 503, payload)
    elif method == "GET" and path == "/cache":
        _async_write(writer, 200, _cache_stats_payload())
    elif method == "POST" and path == "/shutdown":
        _async_write(writer, 200, {"status": "shutting down"})
        if _ASYNC_SERVER is not None:
            asyncio.get_running_loop().call_later(0.05, _close_async_server)
    elif method == "POST" and path == "/cache/clear":
        CACHE.clear()
        _async_write(writer, 200, {"status": "cache cleared"})
    elif method == "POST" and path in ("/generate", "/generate/batch"):
        await _async_generate(path, data, writer)
    elif method == "POST" and path == "/generate/stream":
        if MODEL is None:
            err = _model_ready_error()
            _async_write(writer, err.http_status, {**err.to_dict(), "detail": STARTUP_ERROR})
        else:
            await _async_stream_generate(MODEL, data, writer)
    elif method == "POST" and path == "/embeddings":
        await _async_embeddings(data, writer)
    else:
        _async_write(writer, 404, NotFoundError("not found").to_dict())


async def _handle_async_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Minimal HTTP/1.1 async handler mirroring the sync endpoints."""
    try:
        head = await _read_request_head(reader)
        if head is None:
            return
        method, path, headers = head
        await _async_dispatch(method, path, headers, reader, writer)
    except AiCliError as err:
        _async_write(writer, err.http_status, err.to_dict())
    except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError, TimeoutError, OSError):
        pass
    finally:
        try:
            writer.close()
        except OSError:
            pass


def _close_async_server() -> None:
    if _ASYNC_SERVER is not None:
        _ASYNC_SERVER.close()


async def serve_async(host: str, port: int) -> asyncio.Server:
    """Start the asyncio server and serve until cancelled/closed.

    ``Server.close()`` cancels the internal serve_forever future, which
    surfaces as CancelledError here; treat that as a normal shutdown so
    callers awaiting the serve task don't see a spurious cancellation.
    """
    global _ASYNC_SERVER
    _ASYNC_SERVER = await asyncio.start_server(_handle_async_client, host, port, backlog=64)
    try:
        await _ASYNC_SERVER.serve_forever()
    except asyncio.CancelledError:
        pass
    finally:
        _ASYNC_SERVER.close()
        try:
            await asyncio.wait_for(_ASYNC_SERVER.wait_closed(), timeout=5)
        except (TimeoutError, asyncio.CancelledError):
            pass
    return _ASYNC_SERVER


def warmup(model: Any, max_new_tokens: int = 1) -> None:
    """Run a tiny generation so the first real request is fast."""
    try:
        with GENERATION_LOCK:
            if hasattr(model, "complete"):
                model.complete([{"role": "user", "content": "hi"}], max_new_tokens, 0.0, 0.95)
            else:
                # Bare HF pipeline (also used by tests).
                model("hi", max_new_tokens=max_new_tokens, do_sample=False)
        LOGGER.info("Warmup complete.")
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning(f"Warmup skipped: {exc}")


def load_model_async(model_id: str) -> None:
    """Load the model in a background thread so /health responds immediately."""
    def worker() -> None:
        global MODEL, STARTUP_ERROR
        try:
            MODEL = load_model(model_id)
            warmup(MODEL)
        except SystemExit:
            STARTUP_ERROR = f"failed to load {model_id}"
        except Exception as exc:  # noqa: BLE001
            STARTUP_ERROR = str(exc)[:400]
        LOGGER.info("Model ready." if MODEL is not None else f"Model load failed: {STARTUP_ERROR}")

    threading.Thread(target=worker, daemon=True, name="model-loader").start()


def write_pid() -> None:
    try:
        PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass


def remove_pid() -> None:
    try:
        if PID_FILE.exists() and PID_FILE.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_FILE.unlink()
    except OSError:
        pass


async def _async_entry(args: argparse.Namespace) -> None:
    if args.blocking_load:
        await load_model_asyncio(MODEL_ID)
    else:
        async def _load_bg() -> None:
            try:
                await load_model_asyncio(MODEL_ID)
            except AiCliError as exc:
                LOGGER.warning(f"Model load failed: {exc.message}")
        asyncio.create_task(_load_bg())
    await serve_async(args.host, args.port)


def _run_async_mode(args: argparse.Namespace) -> int:
    write_pid()
    LOGGER.info(f"AI server (async) listening at http://{args.host}:{args.port}")
    try:
        asyncio.run(_async_entry(args))
    except KeyboardInterrupt:
        pass
    finally:
        remove_pid()
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ai-server")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face model id")
    parser.add_argument("--host", default=os.environ.get("AI_SERVER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AI_SERVER_PORT", "8787")))
    parser.add_argument("--no-warmup", action="store_true", help="Never run a warmup generation")
    parser.add_argument("--blocking-load", action="store_true", help="Load the model before serving")
    parser.add_argument("--no-auth", action="store_true",
                        help="Disable the bearer-token check (only safe on a single-user box)")
    parser.add_argument("--async", dest="async_mode", action="store_true",
                        help="Serve via asyncio (same endpoints; /health stays responsive)")
    return parser


class _Server(ThreadingHTTPServer):
    # Deeper listen backlog so bursts of concurrent clients (e.g.
    # coalesced identical prompts) are not refused at accept time.
    request_queue_size = 64


def main() -> int:
    global MODEL_ID, SERVER_TOKEN

    args = _build_parser().parse_args()

    # Refuse to serve a non-loopback address without authentication: that would
    # expose model inference (and /shutdown) to the whole network.
    loopback = args.host in server_auth.LOOPBACK_HOSTS
    if args.no_auth and not loopback:
        LOGGER.error(
            "Error: --no-auth requires a loopback --host "
            f"(got {args.host}); refusing to expose an unauthenticated server"
        )
        return 2
    SERVER_TOKEN = "" if args.no_auth else server_auth.load_or_create()

    MODEL_ID = args.model
    if args.async_mode:
        return _run_async_mode(args)

    if args.blocking_load:
        try:
            MODEL = load_model(MODEL_ID)
            if not args.no_warmup:
                warmup(MODEL)
        except SystemExit:
            LOGGER.error(f"Error: could not load model '{MODEL_ID}'")
            return 1
    else:
        load_model_async(MODEL_ID)

    server = _Server((args.host, args.port), Handler)
    write_pid()
    LOGGER.info(f"AI server listening at http://{args.host}:{args.port}")
    LOGGER.info("POST /generate | GET /health | GET /cache | POST /cache/clear")

    def handle_signal(signum: int, frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, handle_signal)
        except (ValueError, OSError):
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        remove_pid()
    return 0


if __name__ == "__main__":
    sys.exit(main())
