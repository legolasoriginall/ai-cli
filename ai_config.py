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
<<<<<<< HEAD
import sys
from pathlib import Path
from typing import Any, Literal
=======
from collections.abc import Callable
from pathlib import Path
from typing import Any
>>>>>>> origin/main

from errors import ConfigError, ConfigParseError

Provider = Literal["local", "opencode", "blockrun"]


class ConfigDict(dict):
    """Type-safe config dictionary."""

    provider: Provider
    model: str
    temperature: float
    top_p: float
    max_tokens: int
    agent_max_iter: int
    system: str
    session: str
    failover: bool
    language: str


DEFAULTS: ConfigDict = ConfigDict(
    provider="local",
    model="Qwen/Qwen2.5-1.5B-Instruct",
    temperature=0.7,
    top_p=0.95,
    max_tokens=300,
    agent_max_iter=10,
    system="",
    session="",
    failover=True,
    language="",
)

# On-disk schema version. Files written by save_config carry "_version";
# older files without it are migrated by migrate_config() on load.
CONFIG_VERSION = 2
VERSION_KEY = "_version"

<<<<<<< HEAD
# Validation rules for config values. Note: bool is a subclass of int in
# Python, so numeric validators must reject it explicitly (True is not a
# valid temperature / token count).
def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


VALIDATORS: dict[str, Any] = {
    "provider": lambda v: v in ("local", "opencode", "blockrun"),
=======
# Validation rules for config values
VALIDATORS: dict[str, Callable[[Any], bool]] = {
    "provider": lambda v: v in ("local", "opencode", "blockrun", "distributed"),
>>>>>>> origin/main
    "model": lambda v: isinstance(v, str) and len(v) > 0,
    "temperature": lambda v: _is_number(v) and 0 <= v <= 2,
    "top_p": lambda v: _is_number(v) and 0 <= v <= 1,
    "max_tokens": lambda v: _is_int(v) and 1 <= v <= 32768,
    "agent_max_iter": lambda v: _is_int(v) and 1 <= v <= 100,
    "system": lambda v: isinstance(v, str),
    "session": lambda v: isinstance(v, str),
    "failover": lambda v: isinstance(v, bool),
    "language": lambda v: isinstance(v, str),
}

# Legacy (v1) camelCase keys -> current snake_case keys.
_LEGACY_KEYS: dict[str, str] = {
    "maxTokens": "max_tokens",
    "topP": "top_p",
    "agentMaxIter": "agent_max_iter",
    "maxNewTokens": "max_tokens",
}


def migrate_config(data: dict[str, Any]) -> dict[str, Any]:
    """Return a current-version copy of a raw config mapping. Pure function.

    v1 files (no ``_version``) may use camelCase keys; they are renamed.
    The current key wins when both spellings are present. Unknown keys are
    left in place (load_config filters them) so migration never loses data
    silently. The result always carries ``_version == CONFIG_VERSION``.
    """
    out = dict(data)
    version = out.get(VERSION_KEY, out.get("version", 1))
    try:
        version = int(version)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        version = 1
    if version < 2:
        for legacy, current in _LEGACY_KEYS.items():
            if legacy in out:
                out.setdefault(current, out.pop(legacy))
                out.pop(legacy, None)
    out.pop("version", None)
    out[VERSION_KEY] = CONFIG_VERSION
    return out

ENV_MAP: dict[str, str] = {
    "AI_PROVIDER": "provider",
    "AI_MODEL": "model",
    "AI_TEMPERATURE": "temperature",
    "AI_TOP_P": "top_p",
    "AI_MAX_TOKENS": "max_tokens",
    "AI_AGENT_MAX_ITER": "agent_max_iter",
    "AI_SYSTEM": "system",
    "AI_SESSION": "session",
    "AI_LANGUAGE": "language",
}

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}

DEFAULT_PATH = Path(
    os.environ.get("AI_CONFIG_FILE", os.path.expanduser("~/.ai-cli.json"))
)

<<<<<<< HEAD

=======
>>>>>>> origin/main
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
        except (TypeError, ValueError, OverflowError):
            return default
    if isinstance(default, float):
        try:
            return float(value)
        except (TypeError, ValueError, OverflowError):
            return default
    return "" if value is None else str(value)


def validate_config(config: dict[str, Any]) -> tuple[bool, list[str]]:
    """Validate config values. Returns (is_valid, list_of_errors)."""
    errors: list[str] = []
    for key, validator in VALIDATORS.items():
        if key in config and not validator(config[key]):
            errors.append(f"config '{key}': invalid value {config[key]!r}")
    unknown = sorted(set(config) - set(DEFAULTS) - {VERSION_KEY})
    if unknown:
        errors.append(f"config: unknown key(s) {', '.join(unknown)}")
    return len(errors) == 0, errors


<<<<<<< HEAD
def validate_or_raise(config: dict[str, Any]) -> ConfigDict:
    """Validate strictly; raise ConfigError (code=config_invalid) on failure."""
    valid, errors = validate_config(config)
    if not valid:
        raise ConfigError(
            "invalid configuration",
            hint="fix the listed keys or delete the config file to reset defaults",
            context={"errors": errors},
        )
    return ConfigDict(config)


def _read_config_file(target: Path, strict: bool) -> dict[str, Any]:
    """Parse + migrate the file; {} on any problem unless strict."""
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        if strict:
            raise ConfigParseError(
                f"cannot parse config file {target}: {exc}",
                hint="fix the JSON or delete/rename the file",
                context={"path": str(target)}) from exc
        print(f"Warning: ignoring unreadable config {target}: {exc} (using defaults)",
              file=sys.stderr)
        return {}
    if not isinstance(data, dict):
        if strict:
            raise ConfigParseError(
                f"config file {target} must contain a JSON object",
                context={"path": str(target)})
        return {}
    migrated = migrate_config(data)
    unknown = sorted(set(migrated) - set(DEFAULTS) - {VERSION_KEY})
    if unknown and strict:
        raise ConfigError("unknown config key(s)",
                          context={"unknown_keys": unknown, "path": str(target)})
    return migrated


def _revert_invalid(config: ConfigDict) -> None:
    """Warn per invalid key and reset it to its default (as the message promises)."""
    for key, validator in VALIDATORS.items():
        if key in config and not validator(config[key]):
            print(f"Warning: config '{key}': invalid value {config[key]!r} (using default)",
                  file=sys.stderr)
            config[key] = DEFAULTS[key]


def load_config(path: Path | None = None, *, strict: bool = False) -> ConfigDict:
    """Load config: defaults < file (migrated) < environment.

    Non-strict (default) never raises for a bad file: unparseable content
    warns and falls back to defaults, invalid values warn and revert to
    their default. ``strict=True`` raises ConfigParseError / ConfigError
    instead — for tooling that must not silently invent settings.
    """
    config = ConfigDict(DEFAULTS)
=======
def load_config(path: Path | None = None) -> dict[str, Any]:
    config: dict[str, Any] = dict(DEFAULTS)
>>>>>>> origin/main
    target = Path(path) if path else DEFAULT_PATH
    if target.exists():
        config.update({k: v for k, v in _read_config_file(target, strict).items()
                       if k in DEFAULTS})
    for env, key in ENV_MAP.items():
        if env in os.environ:
            config[key] = os.environ[env]
    for key, default in DEFAULTS.items():
        config[key] = _coerce(config.get(key), default)
    valid, errors = validate_config(config)
    if not valid:
        if strict:
            raise ConfigError(
                "invalid configuration",
                hint="fix the listed keys or delete the config file to reset defaults",
                context={"errors": errors})
        _revert_invalid(config)
    return config


<<<<<<< HEAD
def save_config(config: ConfigDict, path: Path | None = None, *, strict: bool = False) -> str:
    """Write only known, valid keys plus the schema version.

    Invalid values revert to defaults (or raise ConfigError when strict),
    so a saved file is always loadable.
    """
=======
def save_config(config: dict[str, Any], path: Path | None = None) -> str:
>>>>>>> origin/main
    target = Path(path) if path else DEFAULT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    for key, default in DEFAULTS.items():
        value = _coerce(config.get(key, default), default)
        if not VALIDATORS[key](value):
            if strict:
                raise ConfigError(
                    "invalid configuration",
                    context={"errors": [f"config '{key}': invalid value {value!r}"]})
            value = default
        data[key] = value
    data[VERSION_KEY] = CONFIG_VERSION
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(target)


def init_config(path: Path | None = None) -> str:
    return save_config(ConfigDict(DEFAULTS), path)
