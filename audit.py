"""Audit logging for ai-cli autonomous execution.

Every command or MCP tool call the agent makes is appended to a local
JSONL audit log. Nothing is hidden. Oversight is always possible.

Log: ~/.ai-cli/audit.jsonl
"""

import json
import os
import time
from pathlib import Path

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
    meta: dict | None = None,
) -> None:
    """Append one audit entry. Never raises."""
    try:
        AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": int(time.time()),
            "action": action,          # "shell" | "mcp" | "plan" | "complete" | "blocked"
            "detail": detail,
            "ok": ok,
            "session": session,
        }
        if meta:
            entry["meta"] = meta
        with AUDIT_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def history(limit: int = 50) -> list:
    """Return the most recent audit entries (newest last)."""
    if not AUDIT_FILE.exists():
        return []
    out = []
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


def format_history(entries: list) -> str:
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
