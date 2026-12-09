"""Persistent session storage for ai-cli (inspired by `alphacode --resume`)."""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from redaction import write_private

SESSION_DIR = Path(
    os.environ.get("AI_SESSION_DIR", os.path.expanduser("~/.local/share/ai-cli/sessions"))
)


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:60]


def session_path(name: str = "default") -> Path:
    return SESSION_DIR / f"{_slug(name)}.json"


def save_session(name: str, history: str, metadata: dict[str, Any] | None = None) -> str:
    path = session_path(name)
    data = {
        "name": name,
        "updated": datetime.now().isoformat(timespec="seconds"),
        "history": history,
        "metadata": metadata or {},
    }
    # Chat history can contain anything the user pasted; keep it owner-only.
    write_private(path, json.dumps(data, indent=2, ensure_ascii=False), mode=0o600)
    return str(path)


def load_session(name: str = "default") -> dict[str, Any] | None:
    path = session_path(name)
    if not path.exists():
        return None
    try:
        return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def list_sessions() -> list[dict[str, Any]]:
    if not SESSION_DIR.exists():
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(SESSION_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            out.append({
                "name": data.get("name", path.stem),
                "updated": data.get("updated", ""),
                "turns": data.get("history", "").count("User:"),
            })
        except (OSError, ValueError):
            continue
    return out


def delete_session(name: str) -> bool:
    path = session_path(name)
    if path.exists():
        path.unlink()
        return True
    return False
