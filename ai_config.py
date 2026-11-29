"""Configuration for ai-cli.

Loads defaults from ~/.ai-cli.json (or AI_CONFIG_FILE) so users don't have to
repeat flags on every command. Environment variables override the file.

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
from pathlib import Path

DEFAULT_PATH = Path(
    os.environ.get("AI_CONFIG_FILE", os.path.expanduser("~/.ai-cli.json"))
)

DEFAULTS = {
    "provider": "local",
    "model": "Qwen/Qwen2.5-0.5B-Instruct",
    "temperature": 0.8,
    "top_p": 0.95,
    "max_tokens": 150,
    "agent_max_iter": 10,
    "system": "",
    "session": "",
    "failover": True,
}


def load_config(path: Path | None = None) -> dict:
    config = dict(DEFAULTS)
    target = Path(path) if path else DEFAULT_PATH
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                config.update({k: v for k, v in data.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
    # Environment overrides (AI_PROVIDER, AI_MODEL, AI_TEMPERATURE, ...).
    env_map = {
        "AI_PROVIDER": "provider",
        "AI_MODEL": "model",
        "AI_TEMPERATURE": "temperature",
        "AI_TOP_P": "top_p",
        "AI_MAX_TOKENS": "max_tokens",
        "AI_AGENT_MAX_ITER": "agent_max_iter",
        "AI_SYSTEM": "system",
        "AI_SESSION": "session",
    }
    for env, key in env_map.items():
        if env in os.environ:
            config[key] = os.environ[env]
    # Numeric coercion.
    for key in ("temperature", "top_p"):
        try:
            config[key] = float(config[key])
        except (TypeError, ValueError):
            config[key] = DEFAULTS[key]
    for key in ("max_tokens", "agent_max_iter"):
        try:
            config[key] = int(config[key])
        except (TypeError, ValueError):
            config[key] = DEFAULTS[key]
    return config


def save_config(config: dict, path: Path | None = None) -> str:
    target = Path(path) if path else DEFAULT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    data = {k: v for k, v in config.items() if k in DEFAULTS}
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(target)


def init_config(path: Path | None = None) -> str:
    return save_config(dict(DEFAULTS), path)
