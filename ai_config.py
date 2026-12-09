"""Configuration for ai-cli.

Loads defaults from ~/.ai-cli.json (or AI_CONFIG_FILE) so users don't have to
repeat flags on every command. Environment variables override the file, and
explicit CLI flags override both.

Example ~/.ai-cli.json:
{
  "provider": "opencode",
  "model": "opencode/big-pickle",
  "temperature": 0.7,
  "max_tokens": 200,
  "system": "Answer in Persian"
}
"""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(
    os.environ.get("AI_CONFIG_FILE", os.path.expanduser("~/.ai-cli.json"))
)

DEFAULTS = {
    "provider": "local",
    "model": "Qwen/Qwen2.5-1.5B-Instruct",
    "temperature": 0.7,
    "top_p": 0.95,
    "max_tokens": 300,
    "agent_max_iter": 10,
    "system": "",
    "session": "",
    "failover": True,
    "language": "",
    "distributed_url": "http://127.0.0.1:8080",
}

# Validation rules for config values
VALIDATORS: dict[str, Callable[[Any], bool]] = {
    "provider": lambda v: v in ("local", "opencode", "blockrun", "distributed"),
    "model": lambda v: isinstance(v, str) and len(v) > 0,
    "temperature": lambda v: isinstance(v, (int, float)) and 0 <= v <= 2,
    "top_p": lambda v: isinstance(v, (int, float)) and 0 <= v <= 1,
    "max_tokens": lambda v: isinstance(v, int) and 1 <= v <= 32768,
    "agent_max_iter": lambda v: isinstance(v, int) and 1 <= v <= 100,
    "system": lambda v: isinstance(v, str),
    "session": lambda v: isinstance(v, str),
    "failover": lambda v: isinstance(v, bool),
    "language": lambda v: isinstance(v, str),
    "distributed_url": lambda v: isinstance(v, str) and len(v) > 0,
}

ENV_MAP = {
    "AI_PROVIDER": "provider",
    "AI_MODEL": "model",
    "AI_TEMPERATURE": "temperature",
    "AI_TOP_P": "top_p",
    "AI_MAX_TOKENS": "max_tokens",
    "AI_AGENT_MAX_ITER": "agent_max_iter",
    "AI_SYSTEM": "system",
    "AI_SESSION": "session",
    "AI_LANGUAGE": "language",
    "AI_DISTRIBUTED_URL": "distributed_url",
}

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def _coerce(value: Any, default: Any) -> Any:
    """Cast a raw config/env value to the type of its default."""
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        return default
    if isinstance(default, int):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default
    if isinstance(default, float):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
    return "" if value is None else str(value)


def validate_config(config: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate config values. Returns (is_valid, list_of_errors)."""
    errors: list[str] = []
    for key, validator in VALIDATORS.items():
        if key in config and not validator(config[key]):
            errors.append(f"config '{key}': invalid value {config[key]!r}")
    return len(errors) == 0, errors


def load_config(path: Path | None = None) -> dict[str, Any]:
    config: dict[str, Any] = dict(DEFAULTS)
    target = Path(path) if path else DEFAULT_PATH
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                config.update({k: v for k, v in data.items() if k in DEFAULTS})
        except (OSError, ValueError):
            # Log but continue with defaults
            pass

    for env, key in ENV_MAP.items():
        if env in os.environ:
            config[key] = os.environ[env]

    for key, default in DEFAULTS.items():
        config[key] = _coerce(config.get(key), default)

    # Validate final config
    valid, errors = validate_config(config)
    if not valid:
        # Print warnings but continue with defaults for invalid values
        for err in errors:
            print(f"Warning: {err} (using default)", file=__import__("sys").stderr)

    return config


def save_config(config: dict[str, Any], path: Path | None = None) -> str:
    target = Path(path) if path else DEFAULT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {k: config[k] for k in DEFAULTS if k in config}
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(target)


def init_config(path: Path | None = None) -> str:
    return save_config(dict(DEFAULTS), path)
