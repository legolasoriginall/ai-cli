#!/usr/bin/env python3
"""Persistent model server for ai-cli.

Loads the Hugging Face model once and serves generation requests over a
local HTTP API. Removes the multi-minute model reload on every agent step.
Binds only to 127.0.0.1 by default.

Features:
  - Conversation history support (chat no longer loses context)
  - LRU response cache for identical prompts (saves CPU and battery)
  - Thread-safe generation serialization
  - Graceful shutdown + warmup on startup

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

from ai_engine import DEFAULT_MODEL, generate_with_pipe, load_pipeline
from ai_utils import compose_prompt, extract_bash_command

# Token-prefix cache: tokenize static prompt prefixes only once. Safe and
# effective on CPU where tokenization itself costs measurable time.
TOKEN_CACHE = OrderedDict()
TOKEN_CACHE_MAX = int(os.environ.get("AI_TOKEN_CACHE_SIZE", "64"))
TOKEN_LOCK = threading.Lock()


def cached_encode(tokenizer, text: str):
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

PIPE = None
MODEL_ID = ""
STARTUP_ERROR = ""
# A single pipeline is not thread-safe: serialize generation requests.
GENERATION_LOCK = threading.Lock()
# LRU cache: identical prompts get an instant answer with zero CPU.
CACHE = OrderedDict()
CACHE_LOCK = threading.Lock()
CACHE_MAX = int(os.environ.get("AI_CACHE_SIZE", "128"))
CACHE_HITS = 0
CACHE_MISSES = 0


def make_cache_key(data: dict) -> str:
    """Stable key for a generation request."""
    relevant = {
        "model": MODEL_ID,
        "prompt": data.get("prompt", ""),
        "system": data.get("system", ""),
        "history": data.get("history", ""),
        "command_only": bool(data.get("command_only")),
        "max_new_tokens": int(data.get("max_new_tokens", 150)),
        "temperature": float(data.get("temperature", 0.8)),
        "top_p": float(data.get("top_p", 0.95)),
    }
    return json.dumps(relevant, sort_keys=True, ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Keep logs quiet on mobile; only errors matter.
        if "POST" in fmt and "404" in (args[1] if len(args) > 1 else ""):
            print("[server] " + (fmt % args), file=sys.stderr)

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # Client closed the connection early (e.g. piping to `head`).
            # Nothing to do — the response was simply not needed.
            pass

    def do_GET(self):
        # CACHE_HITS/MISSES are read here; assignments happen in do_POST.
        if self.path == "/health":
            self._send(
                200 if PIPE is not None else 503,
                {
                    "status": "ok" if PIPE is not None else "error",
                    "model": MODEL_ID,
                    "error": STARTUP_ERROR,
                    "cache_size": len(CACHE),
                },
            )
        elif self.path == "/cache":
            self._send(
                200,
                {
                    "size": len(CACHE),
                    "max": CACHE_MAX,
                    "hits": CACHE_HITS,
                    "misses": CACHE_MISSES,
                },
            )
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        global CACHE_HITS, CACHE_MISSES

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
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception as exc:  # noqa: BLE001
            self._send(400, {"error": f"bad request: {exc}"})
            return

        if PIPE is None:
            self._send(503, {"error": "model not loaded", "detail": STARTUP_ERROR})
            return

        key = make_cache_key(data)
        with CACHE_LOCK:
            if key in CACHE:
                CACHE_HITS += 1
                CACHE.move_to_end(key)
                self._send(200, {"model": MODEL_ID, "generated_text": CACHE[key], "cached": True})
                return
            CACHE_MISSES += 1

        # FIX: history is honored and role markers are never duplicated.
        full_prompt = compose_prompt(
            data.get("prompt", ""),
            system=data.get("system", ""),
            history=data.get("history", ""),
            command_only=bool(data.get("command_only")),
        )

        try:
            with GENERATION_LOCK:
                generated = generate_with_pipe(
                    PIPE,
                    full_prompt,
                    int(data.get("max_new_tokens", 150)),
                    float(data.get("temperature", 0.8)),
                    float(data.get("top_p", 0.95)),
                    strip_prompt=True,
                )
        except Exception as exc:  # noqa: BLE001
            self._send(500, {"error": f"generation failed: {exc}"})
            return

        answer = generated.strip()
        # For command-only requests, return just the extracted bash command.
        if data.get("command_only"):
            answer = extract_bash_command(answer)
        if CACHE_MAX > 0:
            with CACHE_LOCK:
                CACHE[key] = answer
                CACHE.move_to_end(key)
                while len(CACHE) > CACHE_MAX:
                    CACHE.popitem(last=False)

        self._send(200, {"model": MODEL_ID, "generated_text": answer, "cached": False})


def warmup(pipe, max_new_tokens: int = 1) -> None:
    """Run a tiny generation so the first real request is fast."""
    try:
        with GENERATION_LOCK:
            pipe("hi", max_new_tokens=max_new_tokens, do_sample=False)
        print("Warmup complete.", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"Warmup skipped: {exc}", file=sys.stderr)


def load_model_async(model_id: str) -> None:
    """Load the model in a background thread so /health responds immediately."""
    def worker():
        global PIPE, STARTUP_ERROR
        try:
            PIPE = load_pipeline(model_id)
        except SystemExit as exc:
            STARTUP_ERROR = str(exc)
        if PIPE is not None:
            warmup(PIPE)
    threading.Thread(target=worker, daemon=True, name="model-loader").start()


def main() -> int:
    global MODEL_ID, PIPE, STARTUP_ERROR

    parser = argparse.ArgumentParser(prog="ai-server")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face model id")
    parser.add_argument(
        "--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("AI_SERVER_PORT", "8787"))
    )
    parser.add_argument(
        "--no-warmup", action="store_true", help="Skip startup warmup generation"
    )
    args = parser.parse_args()

    MODEL_ID = args.model
    # Start the HTTP server first, then load the model in the background.
    # /health will report 503 until the model is ready; clients poll it.
    if not args.no_warmup:
        load_model_async(MODEL_ID)
    else:
        try:
            PIPE = load_pipeline(MODEL_ID)
        except SystemExit as exc:
            STARTUP_ERROR = str(exc)

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"AI server listening at http://{args.host}:{args.port}", file=sys.stderr)
    print("POST /generate | GET /health | GET /cache | POST /cache/clear", file=sys.stderr)
    print("Model loading in background; /health becomes ready when done.", file=sys.stderr)

    def handle_sigterm(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, handle_sigterm)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    main()
