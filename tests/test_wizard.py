"""Tests for the interactive wizard, including freellmapi provider."""

import wizard as w


def test_free_models_include_freellmapi():
    names = [name for name, _note in w.FREE_MODELS]
    assert "freellmapi/gpt-4o-mini" in names


def test_choose_provider_freellmapi(monkeypatch):
    monkeypatch.setattr(w, "prompt", lambda text, default="": "4")
    assert w.choose_provider(current="freellmapi") == "freellmapi"


def test_choose_provider_freellmapi_from_local_default(monkeypatch):
    monkeypatch.setattr(w, "prompt", lambda text, default="": "4")
    assert w.choose_provider(current="local") == "freellmapi"


def test_choose_model_freellmapi(monkeypatch):
    monkeypatch.setattr(w, "prompt", lambda text, default="": "4")
    model = w.choose_model("freellmapi", "opencode/hy4-flash-free")
    assert model == "freellmapi/gpt-4o-mini"
