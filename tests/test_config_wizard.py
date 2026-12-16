from pathlib import Path
from typing import Any

import ai_config
import wizard


def test_defaults() -> None:
    cfg = ai_config.load_config(Path("/nonexistent/config.json"))
    assert cfg["provider"] == "local"
    assert cfg["model"] == ai_config.DEFAULTS["model"]
    assert cfg["temperature"] == ai_config.DEFAULTS["temperature"]
    assert cfg["failover"] is True


def test_load_config_from_file(tmp_path: Path, monkeypatch: Any) -> None:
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


def test_env_override(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setenv("AI_PROVIDER", "opencode")
    monkeypatch.setenv("AI_TEMPERATURE", "0.3")
    cfg = ai_config.load_config(tmp_path / "none.json")
    assert cfg["provider"] == "opencode"
    assert cfg["temperature"] == 0.3


def test_save_and_reload(tmp_path: Path) -> None:
    target = tmp_path / "cfg.json"
    cfg = ai_config.load_config(target)
    cfg["provider"] = "opencode"
    ai_config.save_config(cfg, target)
    reloaded = ai_config.load_config(target)
    assert reloaded["provider"] == "opencode"


def test_invalid_numeric_falls_back(tmp_path: Path) -> None:
    target = tmp_path / "cfg.json"
    target.write_text('{"temperature":"bad","max_tokens":"oops"}', encoding="utf-8")
    cfg = ai_config.load_config(target)
    assert cfg["temperature"] == ai_config.DEFAULTS["temperature"]
    assert cfg["max_tokens"] == ai_config.DEFAULTS["max_tokens"]


def test_wizard_choose_provider(monkeypatch: Any) -> None:
    monkeypatch.setattr(wizard, "prompt", lambda text, default="": "2")
    assert wizard.choose_provider("local") == "opencode"
    monkeypatch.setattr(wizard, "prompt", lambda text, default="": "1")
    assert wizard.choose_provider("opencode") == "local"


def test_wizard_choose_model_number(monkeypatch: Any) -> None:
    monkeypatch.setattr(wizard, "prompt", lambda text, default="": "1")
    model = wizard.choose_model("opencode", "")
    assert model.startswith("opencode/")
