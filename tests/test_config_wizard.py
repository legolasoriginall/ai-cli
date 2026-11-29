import os
import sys
from pathlib import Path

import ai_config
import wizard


def test_defaults():
    cfg = ai_config.load_config(Path("/nonexistent/config.json"))
    assert cfg["provider"] == "local"
    assert cfg["model"] == "Qwen/Qwen2.5-0.5B-Instruct"
    assert cfg["temperature"] == 0.8
    assert cfg["failover"] is True


def test_load_config_from_file(tmp_path: Path, monkeypatch):
    target = tmp_path / "cfg.json"
    target.write_text(
        '{"provider":"opencode","model":"opencode/big-pickle","temperature":0.5,"max_tokens":99}',
        encoding="utf-8",
    )
    cfg = ai_config.load_config(target)
    assert cfg["provider"] == "opencode"
    assert cfg["model"] == "opencode/big-pickle"
    assert cfg["temperature"] == 0.5
    assert cfg["max_tokens"] == 99


def test_env_override(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "opencode")
    monkeypatch.setenv("AI_TEMPERATURE", "0.3")
    cfg = ai_config.load_config(tmp_path / "none.json")
    assert cfg["provider"] == "opencode"
    assert cfg["temperature"] == 0.3


def test_save_and_reload(tmp_path: Path):
    target = tmp_path / "cfg.json"
    cfg = ai_config.load_config(target)
    cfg["provider"] = "opencode"
    ai_config.save_config(cfg, target)
    reloaded = ai_config.load_config(target)
    assert reloaded["provider"] == "opencode"


def test_invalid_numeric_falls_back(tmp_path: Path):
    target = tmp_path / "cfg.json"
    target.write_text('{"temperature":"bad","max_tokens":"oops"}', encoding="utf-8")
    cfg = ai_config.load_config(target)
    assert cfg["temperature"] == 0.8
    assert cfg["max_tokens"] == 150


def test_wizard_choose_provider(monkeypatch):
    monkeypatch.setattr(wizard, "prompt", lambda text, default="": "2")
    assert wizard.choose_provider("local") == "opencode"
    monkeypatch.setattr(wizard, "prompt", lambda text, default="": "1")
    assert wizard.choose_provider("opencode") == "local"


def test_wizard_choose_model_number(monkeypatch):
    monkeypatch.setattr(wizard, "prompt", lambda text, default="": "1")
    model = wizard.choose_model("opencode", "")
    assert model.startswith("opencode/")
