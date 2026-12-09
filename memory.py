"""Persistent memory for ai-cli.

Stores durable facts/notes that persist across sessions. Relevant memories
are injected into the agent context automatically, and can be searched.

Memory file: ~/.ai-cli/memory.json
"""

import json
import os
from pathlib import Path
from typing import Any

MEMORY_FILE = Path(
    os.environ.get(
        "AI_MEMORY_FILE",
        os.path.expanduser("~/.ai-cli/memory.json"),
    )
)


def _load() -> list[dict[str, Any]]:
    if not MEMORY_FILE.exists():
        return []
    try:
        data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict[str, Any]]) -> None:
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_FILE.write_text(
        json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def add(text: str, kind: str = "note", tags: list[str] | None = None) -> dict[str, Any]:
    items = _load()
    entry: dict[str, Any] = {
        "id": len(items) + 1,
        "text": text.strip(),
        "kind": kind,
        "tags": tags or [],
    }
    items.append(entry)
    _save(items)
    return entry


def list_memories() -> list[dict[str, Any]]:
    return list(_load())


def search(query: str, top_n: int = 5) -> list[dict[str, Any]]:
    """Simple keyword relevance over stored memories."""
    import re
    tokens = re.findall(r"[a-z0-9_]+", query.lower())
    scored: list[tuple[int, dict[str, Any]]] = []
    for item in _load():
        haystack = (item["text"] + " " + " ".join(item.get("tags", []))).lower()
        score = sum(1 for t in tokens if t and t in haystack)
        if score:
            scored.append((score, item))
    scored.sort(key=lambda x: -x[0])
    return [item for _s, item in scored[:top_n]]


def clear() -> bool:
    try:
        MEMORY_FILE.unlink()
        return True
    except OSError:
        return False


def format_context(query: str = "", max_chars: int = 2000) -> str:
    """Return a prompt block of relevant memories, or '' if none."""
    items = search(query, top_n=8) if query else list_memories()[-8:]
    if not items:
        return ""
    lines = ["[Long-term memory]"]
    for item in items:
        lines.append(f"- {item['text']}")
    block = "\n".join(lines)
    return block[:max_chars]
