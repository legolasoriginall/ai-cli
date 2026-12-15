"""Pure-function tests for ai_launcher (no engine/model needed)."""
from __future__ import annotations

import pytest

import ai_launcher


@pytest.fixture(autouse=True)
def _not_a_tty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)


def test_parse_defaults() -> None:
    out = ai_launcher.parse_args([])
    assert out["mode"] == "generate"
    assert out["prompt"] == ""
    assert out["options"]["model"] is None


def test_parse_prompt_and_options() -> None:
    # `-p` is the explicit-prompt path (bare words are claimed by the
    # subparsers). Regression: join() used to split the -p string into
    # single characters.
    out = ai_launcher.parse_args(
        ["-m", "org/model", "--temperature", "0.2", "-p", "hello world"]
    )
    assert out["prompt"] == "hello world"
    assert out["options"]["model"] == "org/model"
    assert out["options"]["temperature"] == 0.2


def test_parse_subcommand() -> None:
    out = ai_launcher.parse_args(["doctor"])
    assert out["mode"] == "doctor"


def test_parse_version_exits(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        ai_launcher.parse_args(["--version"])
    assert exc.value.code == 0


def test_build_defaults_from_config() -> None:
    d = ai_launcher.build_defaults({"model": "m1", "temperature": 0.1})
    assert d["model"] == "m1"
    assert d["temperature"] == 0.1
    assert d["provider"] == "local"


def test_build_defaults_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_MODEL", "env-model")
    monkeypatch.setenv("AI_MAX_TOKENS", "42")
    d = ai_launcher.build_defaults({"model": "cfg-model"})
    assert d["model"] == "env-model"
    assert d["max_tokens"] == 42


def test_get_config_value_types() -> None:
    assert ai_launcher.get_config_value({"a": True}, "a") == "true"
    assert ai_launcher.get_config_value({"a": 3}, "a") == "3"
    assert ai_launcher.get_config_value({}, "missing", "dflt") == "dflt"
