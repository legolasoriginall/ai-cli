#!/usr/bin/env python3
"""Persistent model server for ai-cli.

Loads the Hugging Face model once and serves generation requests over a
local HTTP API. This removes the multi-minute model reload on every agent
step. Binds only to 127.0.0.1 by default.

Endpoints:
    GET  /health  -> server/model status
    POST /generate -> {"prompt": ..., "max_new_tokens": ..., ...}
    POST /shutdown -> stop the server
"""

import argparse
import json
import os
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ai_engine import DEFAULT_MODEL, generate_with_pipe, load_pipeline
from ai_utils import wrap_system_prompt, command_only_prompt

PIPE = None
MODEL_ID = ""
STARTUP_ERROR = ""
# A single pipeline is not thread-safe: serialize generation requests.
GENERATION_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[server] " + (fmt % args), file=sys.stderr)

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(
                200 if PIPE is not None else 503,
                {
                    "status": "ok" if PIPE is not None else "error",
                    "model": MODEL_ID,
                    "error": STARTUP_ERROR,
                },
            )
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/shutdown":
            self._send(200, {"status": "shutting down"})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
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

        prompt = data.get("prompt", "")
        system = data.get("system", "")
        if data.get("command_only"):
            prompt = command_only_prompt(prompt)
        if system:
            prompt = wrap_system_prompt(system, prompt)

        try:
            with GENERATION_LOCK:
                generated = generate_with_pipe(
                    PIPE,
                    prompt,
                    int(data.get("max_new_tokens", 150)),
                    float(data.get("temperature", 0.8)),
                    float(data.get("top_p", 0.95)),
                )
        except Exception as exc:  # noqa: BLE001
            self._send(500, {"error": f"generation failed: {exc}"})
            return

        self._send(200, {"model": MODEL_ID, "generated_text": generated.strip()})


def main() -> int:
    global PIPE, MODEL_ID, STARTUP_ERROR

    parser = argparse.ArgumentParser(prog="ai-server")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face model id")
    parser.add_argument(
        "--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)"
    )
    parser.add_argument("--port", type=int, default=int(os.environ.get("AI_SERVER_PORT", 8787)))
    args = parser.parse_args()

    MODEL_ID = args.model
    try:
        PIPE = load_pipeline(MODEL_ID)
    except SystemExit as exc:
        STARTUP_ERROR = str(exc)
        print(f"Server starting without a model: {STARTUP_ERROR}", file=sys.stderr)

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"AI server ready at http://{args.host}:{args.port}", file=sys.stderr)
    print(f"POST /generate | GET /health | POST /shutdown", file=sys.stderr)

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
