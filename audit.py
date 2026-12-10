"""Audit logging for ai-cli autonomous execution.

Every command or MCP tool call the agent makes is appended to a local
JSONL audit log. Nothing is hidden. Oversight is always possible.

Log: ~/.ai-cli/audit.jsonl

The log is created mode 0600 and every recorded command has credential-like
values masked, so the audit trail cannot become a secret store.
"""

import json
import os
import time
from pathlib import Path
from typing import Any

from redaction import redact, tighten

AUDIT_FILE = Path(
    os.environ.get(
        "AI_AUDIT_FILE",
        os.path.expanduser("~/.ai-cli/audit.jsonl"),
    )
)


def record(
    action: str,
    detail: str,
    ok: bool = True,
    session: str = "",
    meta: dict[str, Any] | None = None,
) -> None:
    """Append one audit entry. Never raises."""
    try:
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        tighten(AUDIT_FILE)
        entry = {
            "timestamp": int(time.time()),
            "action": action,          # "shell" | "mcp" | "plan" | "complete" | "blocked"
            "detail": redact(detail),
            "ok": ok,
            "session": session,
        }
        if meta:
            safe_meta: dict[str, Any] = {}
            for key, value in meta.items():
                if isinstance(value, str):
                    safe_meta[key] = redact(value)
                else:
                    try:
                        json.dumps(value, ensure_ascii=False)
                        safe_meta[key] = value
                    except (TypeError, ValueError):
                        safe_meta[key] = repr(value)
            entry["meta"] = safe_meta
        # Append via a private-mode handle so the file is 0600 from creation.
        fd = os.open(AUDIT_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except (OSError, TypeError, ValueError):
        # "Never raises" is the contract: a caller passing an unserialisable
        # meta value must not turn a successful command into a crash.
        pass


def history(limit: int = 50) -> list[Any]:
    """Return the most recent audit entries (newest last)."""
    if not AUDIT_FILE.exists():
        return []
    out: list[Any] = []
    try:
        lines = AUDIT_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def format_history(entries: list[dict[str, Any]]) -> str:
    if not entries:
        return "No audit history yet."
    lines = []
    for entry in entries:
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry.get("timestamp", 0)))
        status = "OK" if entry.get("ok") else "FAIL"
        lines.append(f"{ts} [{status}] {entry.get('action')}: {entry.get('detail', '')[:120]}")
    return "\n".join(lines)


def clear() -> bool:
    try:
        AUDIT_FILE.unlink()
        return True
    except OSError:
        return False
