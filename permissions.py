"""Explicit filesystem permissions for ai-cli.

The user grants access to specific paths. The agent (especially `ai auto`)
should respect these grants for reading/writing, while noting that ultimate
access is still governed by OS permissions for the running user.

Permissions file: ~/.ai-cli/permissions.json
"""

import json
import os
from pathlib import Path

PERMS_FILE = Path(
    os.environ.get(
        "AI_PERMS_FILE",
        os.path.expanduser("~/.ai-cli/permissions.json"),
    )
)


def _load() -> dict:
    if not PERMS_FILE.exists():
        return {"read": [], "write": [], "system": False}
    try:
        data = json.loads(PERMS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("read", [])
            data.setdefault("write", [])
            data.setdefault("system", False)
            return data
    except (OSError, ValueError):
        pass
    return {"read": [], "write": [], "system": False}


def _save(data: dict) -> None:
    PERMS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PERMS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def grant(path: str, kind: str = "read") -> dict:
    data = _load()
    resolved = str(Path(path).expanduser().resolve())
    if kind in ("read", "rw", "all"):
        if resolved not in data["read"]:
            data["read"].append(resolved)
    if kind in ("write", "rw", "all"):
        if resolved not in data["write"]:
            data["write"].append(resolved)
    _save(data)
    return data


def revoke(path: str) -> dict:
    data = _load()
    resolved = str(Path(path).expanduser().resolve())
    data["read"] = [p for p in data["read"] if p != resolved]
    data["write"] = [p for p in data["write"] if p != resolved]
    _save(data)
    return data


def grant_system() -> dict:
    """Grant access to system folders like /etc, /usr, /var, /root (user still needs OS perms)."""
    data = _load()
    data["system"] = True
    for p in ("/etc", "/usr", "/var", "/root", "/opt", "/srv", "/home"):
        if p not in data["read"]:
            data["read"].append(p)
        if p not in data["write"]:
            data["write"].append(p)
    _save(data)
    return data


def is_granted(path: str, kind: str = "read") -> bool:
    data = _load()
    if data.get("system"):
        return True
    resolved = str(Path(path).expanduser().resolve())
    target = data["write"] if kind == "write" else data["read"]
    # grant covers the path itself or any descendant
    for granted in target:
        if resolved == granted or resolved.startswith(granted.rstrip("/") + "/"):
            return True
    return False


def list_permissions() -> dict:
    return _load()


def os_access(path: str, mode: int = os.R_OK) -> bool:
    """Check real OS-level access for the current user."""
    return os.access(str(Path(path).expanduser()), mode)
