"""Free-tier rate-limit awareness for OpenCode models."""

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar, cast

T = TypeVar("T")

LIMIT_FILE = Path(
    __import__("os").environ.get(
        "AI_OPENCODE_LIMIT_FILE",
        __import__("os").path.expanduser("~/.cache/ai-cli/opencode-limit.json"),
    )
)


def retry_with_backoff(
    fn: Callable[[], T],
    attempts: int = 3,
    base_delay: float = 1.0,
    retry_on: type[BaseException] | tuple[type[BaseException], ...] | None = None,
) -> T:
    """Retry `fn` with exponential backoff for transient errors.

    retry_on: optional tuple/list of exception types to retry on. Retries
    RuntimeError/network errors by default. `retryAfterMs` from rate limits
    is honored when present.
    """
    import time as _time
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            if retry_on is not None and not isinstance(exc, retry_on):
                raise
            if attempt >= attempts:
                raise
            delay = base_delay * (2 ** (attempt - 1))
            retry_ms = parse_retry_after(str(exc))
            if retry_ms:
                delay = max(delay, retry_ms / 1000.0)
                # Don't sleep forever on a hard limit; cap the wait.
                delay = min(delay, 30.0)
            _time.sleep(delay)
    raise RuntimeError("unreachable")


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
        data: dict[str, Any] = json.loads(LIMIT_FILE.read_text(encoding="utf-8"))
        return cast(bool, time.time() * 1000 < data.get("retry_at_ms", 0))
    except (OSError, ValueError):
        return False


def reset_in_seconds() -> int:
    try:
        data: dict[str, Any] = json.loads(LIMIT_FILE.read_text(encoding="utf-8"))
        return max(0, int((data.get("retry_at_ms", 0) - time.time() * 1000) / 1000))
    except (OSError, ValueError):
        return 0
