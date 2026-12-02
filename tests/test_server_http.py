"""Tests for the persistent model server (no model is loaded)."""

import json
import os
import socket
import sys
import threading
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_server
from ai_engine import LocalModel


class FakeTokenizer:
    chat_template = "{{ messages }}"
    pad_token_id = 0
    pad_token = "<pad>"
    eos_token = "<eos>"

    def __call__(self, prompt, return_tensors=None):
        return {"input_ids": [[1, 2, 3]], "attention_mask": [[1, 1, 1]]}

    def decode(self, ids, skip_special_tokens=True):
        return "the answer"


class FakeLM:
    """Returns one extra token so decode() produces deterministic text."""

    def generate(self, input_ids, **kwargs):
        return [list(input_ids[0]) + [99]]


def make_model(reply="the answer"):
    model = LocalModel(model=FakeLM(), tokenizer=FakeTokenizer())
    model.reply = reply
    model.complete = lambda messages, n, t, p: model.reply  # type: ignore[assignment]
    return model


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _start(model, cached_max=8):
    port = _free_port()
    ai_server.MODEL = model
    ai_server.MODEL_ID = "fake-model"
    ai_server.STARTUP_ERROR = ""
    ai_server.CACHE.clear()
    ai_server.CACHE_MAX = cached_max
    server = ai_server.ThreadingHTTPServer(("127.0.0.1", port), ai_server.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def _post(url, path, payload):
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url + path, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode())


def _get(url, path):
    with urllib.request.urlopen(url + path, timeout=10) as resp:
        return json.loads(resp.read().decode())


def teardown_function():
    ai_server.MODEL = None
    ai_server.CACHE.clear()


def test_health_reports_ready():
    server, url = _start(make_model())
    try:
        health = _get(url, "/health")
        assert health["status"] == "ok"
        assert health["model"] == "fake-model"
    finally:
        server.shutdown()


def test_health_reports_loading_when_model_missing():
    server, url = _start(None)
    ai_server.MODEL = None
    try:
        try:
            urllib.request.urlopen(url + "/health", timeout=5)
            payload = None
        except urllib.error.HTTPError as exc:
            assert exc.code == 503
            payload = json.loads(exc.read().decode())
        assert payload["status"] == "loading"
    finally:
        server.shutdown()


def test_generate_returns_text_and_caches_second_call():
    server, url = _start(make_model("hello"))
    try:
        first = _post(url, "/generate", {"prompt": "hi", "max_new_tokens": 5})
        second = _post(url, "/generate", {"prompt": "hi", "max_new_tokens": 5})
        assert first["generated_text"] == "hello"
        assert first["cached"] is False
        assert second["cached"] is True
        stats = _get(url, "/cache")
        assert stats["hits"] == 1
    finally:
        server.shutdown()


def test_command_only_extracts_fenced_command():
    server, url = _start(make_model("```bash\nls -l /tmp\n```"))
    try:
        result = _post(url, "/generate", {"prompt": "list tmp", "command_only": True})
        assert result["generated_text"] == "ls -l /tmp"
    finally:
        server.shutdown()


def test_bad_json_is_rejected():
    server, url = _start(make_model())
    try:
        req = urllib.request.Request(
            url + "/generate", data=b"{not json", headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            urllib.request.urlopen(req, timeout=5)
            raised = False
        except urllib.error.HTTPError as exc:
            raised = exc.code == 400
        assert raised
    finally:
        server.shutdown()


def test_shutdown_endpoint_stops_the_server():
    server, url = _start(make_model())
    try:
        assert _post(url, "/shutdown", {})["status"] == "shutting down"
    finally:
        server.server_close()
