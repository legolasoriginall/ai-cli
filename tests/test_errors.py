"""Structured errors: codes, wire shape, and server integration."""

import json
import os
import socket
import sys
import threading
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_server
import errors


def test_to_dict_shape_and_backcompat_error_key():
    err = errors.RateLimitError("rate limit exceeded", hint="wait")
    payload = err.to_dict()
    assert payload["error"] == "rate limit exceeded"  # old clients read this
    assert payload["code"] == "rate_limited"
    assert payload["hint"] == "wait"
    assert err.http_status == 429
    assert err.exit_code == 7


def test_every_code_has_a_unique_stable_string():
    values = [c.value for c in errors.ErrorCode]
    assert len(values) == len(set(values))
    assert all(v == v.lower() and " " not in v for v in values)


def test_subclass_defaults_are_consistent():
    for cls in (errors.ConfigError, errors.ModelLoadError, errors.GenerationError,
                errors.AuthError, errors.PermissionDeniedError, errors.ToolError):
        err = cls("boom")
        assert err.to_dict()["code"] == err.code.value
        assert 400 <= err.http_status <= 599
        assert 1 <= err.exit_code <= 12


def test_classify_maps_builtins_and_passes_through():
    assert errors.classify(ValueError("x")).http_status == 400
    assert errors.classify(FileNotFoundError("x")).code == errors.ErrorCode.NOT_FOUND
    assert errors.classify(PermissionError("x")).code == errors.ErrorCode.PERMISSION_DENIED
    err = errors.AuthError("nope")
    assert errors.classify(err) is err


def test_render_includes_hint_only_when_present():
    assert errors.ConfigError("bad").render() == "[config_invalid] bad"
    assert "Hint:" in errors.ConfigError("bad", hint="fix it").render()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _start():
    port = _free_port()
    ai_server.MODEL = None
    ai_server.MODEL_ID = "fake"
    ai_server.STARTUP_ERROR = ""
    ai_server.RATE_LIMIT_ENABLED = True
    ai_server._rate_limit_buckets.clear()
    server = ai_server.ThreadingHTTPServer(("127.0.0.1", port), ai_server.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}"


def _status_and_body(fn):
    try:
        with fn() as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def test_server_not_found_carries_code():
    server, url = _start()
    try:
        status, body = _status_and_body(lambda: urllib.request.urlopen(url + "/nope", timeout=5))
        assert status == 404
        assert body["code"] == "not_found"
        assert body["error"] == "not found"
    finally:
        server.shutdown()


def test_server_model_loading_carries_code():
    server, url = _start()
    try:
        status, body = _status_and_body(lambda: urllib.request.urlopen(url + "/health", timeout=5))
        assert status == 503
        assert body["status"] == "loading"
        assert body["code"] == "model_not_ready"
    finally:
        server.shutdown()


def test_server_bad_json_carries_code():
    server, url = _start()
    try:
        req = urllib.request.Request(
            url + "/generate", data=b"{oops",
            headers={"Content-Type": "application/json"}, method="POST")
        status, body = _status_and_body(lambda: urllib.request.urlopen(req, timeout=5))
        assert status == 400
        assert body["code"] == "bad_request"
    finally:
        server.shutdown()
