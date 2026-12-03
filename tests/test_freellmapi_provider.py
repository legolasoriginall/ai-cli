"""Tests for the freellmapi free-model provider.

No test touches the network: ``urllib.request.urlopen`` is replaced with a
fake that returns canned responses, mirroring the blockrun provider pattern.
"""

import json

import freellmapi_provider as fl


class _FakeResp:
    """Minimal urllib response: context manager with read() and code."""

    def __init__(self, body, code=200):
        self._body = body
        self.code = code

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _install(urlopen_impl, monkeypatch):
    monkeypatch.setattr(fl.urllib.request, "urlopen", urlopen_impl)


def test_default_model_is_free():
    assert fl.DEFAULT_MODEL in fl.FREE_MODELS


def test_free_models_nonempty():
    assert len(fl.FREE_MODELS) >= 1
    assert fl.DEFAULT_MODEL in fl.FREE_MODELS


def test_list_models_uses_catalog_when_free_chat_offered(monkeypatch):
    catalog = {
        "data": [
            {"id": "gpt-4o-mini", "billing_mode": "free", "categories": ["chat"], "pricing": {"input": 0, "output": 0}},
            {"id": "gpt-4o", "billing_mode": "paid", "categories": ["chat"], "pricing": {"input": 5, "output": 15}},
            {"id": "whisper-1", "billing_mode": "free", "categories": ["audio"], "pricing": {"input": 0, "output": 0}},
            {"id": "no-price-chat", "categories": ["chat"]},
        ]
    }

    def fake_open(req, *a, **k):
        return _FakeResp(json.dumps(catalog).encode("utf-8"))

    _install(fake_open, monkeypatch)
    models = fl.list_models()
    assert models == ["gpt-4o-mini", "no-price-chat"]


def test_list_models_falls_back_to_free_models(monkeypatch):
    def fake_open(req, *a, **k):
        raise OSError("catalog unreachable")

    _install(fake_open, monkeypatch)
    models = fl.list_models()
    assert models == list(fl.FREE_MODELS)


def test_list_models_nonjson_falls_back(monkeypatch):
    def fake_open(req, *a, **k):
        return _FakeResp(b"<html>not json</html>")

    _install(fake_open, monkeypatch)
    models = fl.list_models()
    assert models == list(fl.FREE_MODELS)


def test_is_available_true_on_success(monkeypatch):
    def fake_open(req, *a, **k):
        return _FakeResp(b"{}")

    _install(fake_open, monkeypatch)
    assert fl.is_available() is True


def test_is_available_false_on_error(monkeypatch):
    def fake_open(req, *a, **k):
        raise OSError("network down")

    _install(fake_open, monkeypatch)
    assert fl.is_available() is False


def test_generate_returns_text_and_served_model(monkeypatch):
    payload = {
        "model": "gpt-4o-mini",
        "choices": [{"message": {"content": "Hello from freellmapi"}}],
    }

    def fake_open(req, *a, **k):
        assert req.method == "POST"
        assert req.get_method() == "POST"
        return _FakeResp(json.dumps(payload).encode("utf-8"))

    _install(fake_open, monkeypatch)
    text, served = fl.generate("hi", model="gpt-4o-mini", return_served=True)
    assert text == "Hello from freellmapi"
    assert served == "gpt-4o-mini"


def test_generate_without_return_served_returns_text_only(monkeypatch):
    payload = {"model": "gpt-4o-mini", "choices": [{"message": {"content": "ok"}}]}

    def fake_open(req, *a, **k):
        return _FakeResp(json.dumps(payload).encode("utf-8"))

    _install(fake_open, monkeypatch)
    assert fl.generate("hi") == "ok"


def test_generate_raises_on_no_choices(monkeypatch):
    def fake_open(req, *a, **k):
        return _FakeResp(json.dumps({"model": "gpt-4o-mini"}).encode("utf-8"))

    _install(fake_open, monkeypatch)
    try:
        fl.generate("hi")
    except RuntimeError as exc:
        assert "no choices" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_generate_uses_system_and_history(monkeypatch):
    captured = {}

    def fake_open(req, *a, **k):
        captured["body"] = json.loads(req.data)
        return _FakeResp(json.dumps({"model": "m", "choices": [{"message": {"content": "x"}}]}).encode("utf-8"))

    _install(fake_open, monkeypatch)
    fl.generate("prompt", model="m", system="system msg", history="User: hi\nAssistant: hello")
    messages = captured["body"]["messages"]
    assert messages[0] == {"role": "system", "content": "system msg"}
    assert "User: prompt" in messages[-1]["content"]
    assert messages[-1]["role"] == "user"


# ---------------------------------------------------------------------------
# ai_helper._generate_cloud routing for freellmapi
# ---------------------------------------------------------------------------


def _install_factory_spy(monkeypatch):
    """Replace _cloud_provider_factory with a spy that records the requested name."""

    import ai_helper

    calls = []

    def factory(name: str):
        calls.append(name)

        def generate(prompt, model="gpt-4o-mini", system="", history="", timeout=120,
                     return_served=False, **kwargs):
            return "spy answer", model

        return generate, "gpt-4o-mini", f"{name}/"

    monkeypatch.setattr(ai_helper, "_cloud_provider_factory", factory)
    return calls


def test_generate_cloud_routes_freellmapi_by_prefix(monkeypatch):
    calls = _install_factory_spy(monkeypatch)

    import ai_helper

    text = ai_helper._generate_cloud("freellmapi/gpt-4o-mini", {"prompt": "hi"})
    assert text[0] == "spy answer"
    assert calls == ["freellmapi"]


def test_generate_cloud_routes_freellmapi_by_provider(monkeypatch):
    calls = _install_factory_spy(monkeypatch)

    import ai_helper

    text = ai_helper._generate_cloud("gpt-4o-mini", {"prompt": "hi", "provider": "freellmapi"})
    assert text[0] == "spy answer"
    assert calls == ["freellmapi"]


def test_generate_cloud_freellmapi_uses_default_model_when_empty(monkeypatch):
    calls = _install_factory_spy(monkeypatch)

    import ai_helper

    ai_helper._generate_cloud("", {"prompt": "hi", "provider": "freellmapi"})
    assert calls == ["freellmapi"]


def test_generate_cloud_routes_opencode_when_no_prefix(monkeypatch):
    calls = _install_factory_spy(monkeypatch)

    import ai_helper

    ai_helper._generate_cloud("some-model", {"prompt": "hi"})
    assert calls == ["opencode"]
