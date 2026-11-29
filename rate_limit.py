"""Free-tier rate-limit awareness for OpenCode models."""

import json
import re
import time
from pathlib import Path

LIMIT_FILE = Path(
    __import__("os").environ.get(
        "AI_OPENCODE_LIMIT_FILE",
        __import__("os").path.expanduser("~/.cache/ai-cli/opencode-limit.json"),
    )
)


def parse_retry_after(raw: str) -> int:
    """Extract retryAfterMs from an opencode error response (milliseconds)."""
    match = re.search(r'"retryAfterMs"\s*:\s*(\d+)', raw or "")
    return int(match.group(1)) if match else 0


def record_limit(model: str, retry_ms: int) -> None:
    try:
        LIMIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        LIMIT_FILE.write_text(
            json.dumps({"model": model, "retry_at_ms": int(time.time() * 1000) + retry_ms}),
            encoding="utf-8",
        )
    except OSError:
        pass


def limit_active() -> bool:
    try:
        data = json.loads(LIMIT_FILE.read_text(encoding="utf-8"))
        return time.time() * 1000 < data.get("retry_at_ms", 0)
    except (OSError, ValueError):
        return False


def reset_in_seconds() -> int:
    try:
        data = json.loads(LIMIT_FILE.read_text(encoding="utf-8"))
        return max(0, int((data.get("retry_at_ms", 0) - time.time() * 1000) / 1000))
    except (OSError, ValueError):
        return 0
