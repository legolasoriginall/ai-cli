"""Shared-secret authentication for the local model server.

The server binds to 127.0.0.1, which stops other machines but not other
processes on the same machine, nor a web page that reaches it through DNS
rebinding. Every request therefore carries a bearer token that only the
invoking user can read.

Token storage: ~/.cache/ai-cli/server.token (mode 0600).
Precedence: AI_SERVER_TOKEN env var, then the token file, then generate one.
"""

import os
import secrets
from pathlib import Path

TOKEN_FILE = Path(
    os.environ.get(
        "AI_SERVER_TOKEN_FILE",
        os.path.expanduser("~/.cache/ai-cli/server.token"),
    )
)

# Hosts that may legitimately appear in a Host header for a local server.
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _write_private(path: Path, text: str) -> None:
    """Create or replace a file readable only by the current user."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    # Create with 0600 *before* writing so the secret is never briefly readable.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        # Loop until every byte is written: a short os.write() must not leave a
        # truncated token file behind.
        view = memoryview(text.encode("utf-8"))
        while view:
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_or_create() -> str:
    """Return the server token, creating it on first use."""
    env_token = os.environ.get("AI_SERVER_TOKEN", "").strip()
    if env_token:
        return env_token
    try:
        if TOKEN_FILE.exists():
            token = TOKEN_FILE.read_text(encoding="utf-8").strip()
            if token:
                # Repair permissions left loose by an older version.
                if (TOKEN_FILE.stat().st_mode & 0o077) != 0:
                    os.chmod(TOKEN_FILE, 0o600)
                return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    try:
        _write_private(TOKEN_FILE, token + "\n")
    except OSError:
        # A read-only HOME must not stop the server from starting; the token
        # still exists in memory for this process.
        pass
    return token


def read_existing() -> str:
    """Return the stored token without creating one (client side)."""
    env_token = os.environ.get("AI_SERVER_TOKEN", "").strip()
    if env_token:
        return env_token
    try:
        if TOKEN_FILE.exists():
            return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return ""


def token_matches(expected: str, provided: str) -> bool:
    """Constant-time comparison that never raises on odd input."""
    if not expected or not provided:
        return False
    try:
        return secrets.compare_digest(expected, provided)
    except (TypeError, ValueError):
        return False


def bearer_from_header(value: str) -> str:
    """Extract the token from an `Authorization: Bearer <token>` header."""
    if not value:
        return ""
    parts = value.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def host_allowed(host_header: str) -> bool:
    """Reject Host headers that indicate DNS rebinding.

    A rebinding attack makes the browser send a request to 127.0.0.1 while the
    Host header names the attacker's domain. Only loopback names are valid.
    """
    if not host_header:
        return False
    host = host_header.strip()
    # Strip the port, including IPv6 brackets.
    if host.startswith("["):
        end = host.find("]")
        host = host[: end + 1] if end != -1 else host
    elif ":" in host:
        host = host.rsplit(":", 1)[0]
    return host.lower() in LOOPBACK_HOSTS
