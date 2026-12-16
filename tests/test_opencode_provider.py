import json
from typing import Any

import opencode_provider as oc


def test_extract_text_single_text_event() -> None:
    raw = json.dumps({
        "type": "text",
        "part": {"text": "Hello world"},
    })
    assert oc._extract_text(raw) == "Hello world"


def test_extract_text_multiple_events() -> None:
    lines = [
        json.dumps({"type": "step_start", "part": {}}),
        json.dumps({"type": "text", "part": {"text": "Hello "}}),
        json.dumps({"type": "text", "part": {"text": "world"}}),
        json.dumps({"type": "step_finish", "part": {}}),
    ]
    assert oc._extract_text("\n".join(lines)) == "Hello world"


def test_extract_text_skips_malformed_lines() -> None:
    raw = 'garbage\n' + json.dumps({"type": "text", "part": {"text": "OK"}}) + '\nbad'
    assert oc._extract_text(raw) == "OK"


def test_extract_text_empty() -> None:
    assert oc._extract_text("") == ""


def test_is_opencode_model() -> None:
    assert oc.is_opencode_model("opencode/big-pickle") is True
    assert oc.is_opencode_model("Qwen/Qwen2.5-1.5B-Instruct") is False


def test_free_models_list() -> None:
    assert len(oc.FREE_MODELS) == 11
    assert "opencode/big-pickle" in oc.FREE_MODELS
    assert "opencode/hy4-flash-free" in oc.FREE_MODELS


def test_default_model_is_free() -> None:
    assert oc.DEFAULT_MODEL in oc.FREE_MODELS


def test_is_available(monkeypatch: Any) -> None:
    monkeypatch.setattr(oc, "find_opencode", lambda: "/usr/local/bin/opencode2")
    assert oc.is_available() is True


def test_is_available_false_when_opencode_missing(monkeypatch: Any) -> None:
    monkeypatch.setattr(oc, "find_opencode", lambda: None)
    assert oc.is_available() is False


def test_list_models_returns_list() -> None:
    models = oc.list_models()
    assert isinstance(models, list)
    assert len(models) >= 11
