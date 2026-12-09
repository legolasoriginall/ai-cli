#!/usr/bin/env python3
"""Persistent model server for ai-cli.

Loads the Hugging Face model once and serves generation requests over a
local HTTP API. Removes the multi-minute model reload on every agent step.
Binds only to 127.0.0.1 by default.

Features:
  - Real chat templating (same code path as the CLI, no drift)
  - LRU response cache for identical prompts (saves CPU and battery)
  - Thread-safe generation serialization
  - Graceful shutdown + warmup on startup
  - PID file so `ai stop` also works when the server is wedged

Endpoints:
  GET  /health       -> server/model/cache status
  GET  /cache        -> cache statistics
  POST /cache/clear  -> clear the response cache
  POST /generate     -> {"prompt": ..., "max_new_tokens": ..., ...}
  POST /shutdown     -> stop the server
"""

import argparse
import json
import os
import signal
import sys
import threading
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import server_auth
from ai_engine import DEFAULT_MODEL, DEFAULT_TEMPERATURE, generate_reply, load_model
from ai_utils import extract_bash_command

PID_FILE = Path(os.environ.get("AI_SERVER_PID", os.path.expanduser("~/.cache/ai-cli/server.pid")))

# Shared secret required on every request. Empty disables the check, which is
# only allowed when explicitly opted into (see --no-auth).
SERVER_TOKEN = ""

# Requests larger than this are refused: /generate payloads are prompts, not
# uploads, and an unbounded body is a trivial memory-exhaustion vector.
MAX_BODY_BYTES = int(os.environ.get("AI_MAX_BODY_BYTES", str(2 * 1024 * 1024)))

# Token-prefix cache: tokenize static prompt prefixes only once. Safe and
# effective on CPU where tokenization itself costs measurable time.
TOKEN_CACHE: OrderedDict[int, Any] = OrderedDict()
TOKEN_CACHE_MAX = int(os.environ.get("AI_TOKEN_CACHE_SIZE", "64"))
TOKEN_LOCK = threading.Lock()

MODEL = None
MODEL_ID = ""
STARTUP_ERROR = ""
# A single model instance is not thread-safe: serialize generation requests.
GENERATION_LOCK = threading.Lock()
# LRU cache: identical prompts get an instant answer with zero CPU.
CACHE: OrderedDict[str, str] = OrderedDict()
CACHE_LOCK = threading.Lock()
CACHE_MAX = int(os.environ.get("AI_CACHE_SIZE", "128"))
CACHE_HITS = 0
CACHE_MISSES = 0


def cached_encode(tokenizer: Any, text: str) -> Any:
    key = hash(text)
    with TOKEN_LOCK:
        if key in TOKEN_CACHE:
            TOKEN_CACHE.move_to_end(key)
            return TOKEN_CACHE[key]
    encoded = tokenizer(text, return_tensors="pt")
    with TOKEN_LOCK:
        TOKEN_CACHE[key] = encoded
        TOKEN_CACHE.move_to_end(key)
        while len(TOKEN_CACHE) > TOKEN_CACHE_MAX:
            TOKEN_CACHE.popitem(last=False)
    return encoded


def make_cache_key(data: dict[str, Any]) -> str:
    """Stable key for a generation request."""
    relevant = {
        "model": MODEL_ID,
        "prompt": data.get("prompt", ""),
        "system": data.get("system", ""),
        "history": data.get("history", ""),
        "command_only": bool(data.get("command_only")),
        "max_new_tokens": int(data.get("max_new_tokens", 150)),
        "temperature": float(data.get("temperature", DEFAULT_TEMPERATURE)),
        "top_p": float(data.get("top_p", 0.95)),
    }
    return json.dumps(relevant, sort_keys=True, ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    server_version = "ai-cli-server"
    timeout = 600  # don't drop long generations on slow CPUs

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep logs quiet on mobile; only errors matter.
        if "POST" in fmt and "404" in (args[1] if len(args) > 1 else ""):
            print("[server] " + (fmt % args), file=sys.stderr)

    def _authorized(self) -> bool:
        """Check Host (rebinding) and the bearer token before doing any work."""
        if not server_auth.host_allowed(self.headers.get("Host", "")):
            self._send(403, {"error": "invalid Host header"})
            return False
        if not SERVER_TOKEN:
            return True
        provided = server_auth.bearer_from_header(self.headers.get("Authorization", ""))
        if not server_auth.token_matches(SERVER_TOKEN, provided):
            self._send(401, {"error": "missing or invalid token"})
            return False
        return True

    def _send(self, code: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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
        if not self._authorized():
            return
        if self.path == "/health":
            ready = MODEL is not None
            self._send(
                200 if ready else 503,
                {
                    "status": "ok" if ready else ("error" if STARTUP_ERROR else "loading"),
                    "model": MODEL_ID,
                    "error": STARTUP_ERROR,
                    "cache_size": len(CACHE),
                    "pid": os.getpid(),
                },
            )
        elif self.path == "/cache":
            with CACHE_LOCK:
                self._send(
                    200,
                    {"size": len(CACHE), "max": CACHE_MAX, "hits": CACHE_HITS, "misses": CACHE_MISSES},
                )
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        global CACHE_HITS, CACHE_MISSES

        if not self._authorized():
            return

        if self.path == "/shutdown":
            self._send(200, {"status": "shutting down"})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return

        if self.path == "/cache/clear":
            with CACHE_LOCK:
                CACHE.clear()
                CACHE_HITS = 0
                CACHE_MISSES = 0
            self._send(200, {"status": "cache cleared"})
            return

        if self.path != "/generate":
            self._send(404, {"error": "not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send(400, {"error": "invalid Content-Length"})
            return
        if length < 0 or length > MAX_BODY_BYTES:
            self._send(413, {"error": "request body too large"})
            return
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:  # noqa: BLE001
            self._send(400, {"error": f"bad request: {exc}"})
            return
        if not isinstance(data, dict):
            self._send(400, {"error": "payload must be a JSON object"})
            return

        if MODEL is None:
            status = "error" if STARTUP_ERROR else "model still loading"
            self._send(503, {"error": status, "detail": STARTUP_ERROR})
            return

        key = make_cache_key(data)
        with CACHE_LOCK:
            if key in CACHE:
                CACHE_HITS += 1
                CACHE.move_to_end(key)
                self._send(200, {"model": MODEL_ID, "generated_text": CACHE[key], "cached": True})
                return
            CACHE_MISSES += 1

        try:
            with GENERATION_LOCK:
                answer = generate_reply(
                    MODEL,
                    data.get("prompt", ""),
                    system=data.get("system", ""),
                    history=data.get("history", ""),
                    max_new_tokens=int(data.get("max_new_tokens", 150)),
                    temperature=float(data.get("temperature", DEFAULT_TEMPERATURE)),
                    top_p=float(data.get("top_p", 0.95)),
                    command_only=bool(data.get("command_only")),
                )
        except Exception as exc:  # noqa: BLE001
            self._send(500, {"error": f"generation failed: {exc}"})
            return

        if data.get("command_only"):
            answer = extract_bash_command(answer)
        if CACHE_MAX > 0:
            with CACHE_LOCK:
                CACHE[key] = answer
                CACHE.move_to_end(key)
                while len(CACHE) > CACHE_MAX:
                    CACHE.popitem(last=False)

        self._send(200, {"model": MODEL_ID, "generated_text": answer, "cached": False})


def warmup(model: Any, max_new_tokens: int = 1) -> None:
    """Run a tiny generation so the first real request is fast."""
    try:
        with GENERATION_LOCK:
            if hasattr(model, "complete"):
                model.complete([{"role": "user", "content": "hi"}], max_new_tokens, 0.0, 0.95)
            else:
                # Bare HF pipeline (also used by tests).
                model("hi", max_new_tokens=max_new_tokens, do_sample=False)
        print("Warmup complete.", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"Warmup skipped: {exc}", file=sys.stderr)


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
        print(
            "Model ready." if MODEL is not None else f"Model load failed: {STARTUP_ERROR}",
            file=sys.stderr,
        )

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


def main() -> int:
    global MODEL_ID, SERVER_TOKEN

    parser = argparse.ArgumentParser(prog="ai-server")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face model id")
    parser.add_argument("--host", default=os.environ.get("AI_SERVER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AI_SERVER_PORT", "8787")))
    parser.add_argument("--no-warmup", action="store_true", help="Never run a warmup generation")
    parser.add_argument("--blocking-load", action="store_true", help="Load the model before serving")
    parser.add_argument(
        "--no-auth",
        action="store_true",
        help="Disable the bearer-token check (only safe on a single-user box)",
    )
    args = parser.parse_args()

    # Refuse to serve a non-loopback address without authentication: that would
    # expose model inference (and /shutdown) to the whole network.
    loopback = args.host in server_auth.LOOPBACK_HOSTS
    if args.no_auth and not loopback:
        print(
            "Error: --no-auth requires a loopback --host "
            f"(got {args.host}); refusing to expose an unauthenticated server",
            file=sys.stderr,
        )
        return 2
    SERVER_TOKEN = "" if args.no_auth else server_auth.load_or_create()

    MODEL_ID = args.model
    if args.blocking_load:
        try:
            MODEL = load_model(MODEL_ID)
            if not args.no_warmup:
                warmup(MODEL)
        except SystemExit:
            print(f"Error: could not load model '{MODEL_ID}'", file=sys.stderr)
            return 1
    else:
        load_model_async(MODEL_ID)

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    write_pid()
    print(f"AI server listening at http://{args.host}:{args.port}", file=sys.stderr)
    print("POST /generate | GET /health | GET /cache | POST /cache/clear", file=sys.stderr)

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
