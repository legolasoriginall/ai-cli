"""Secret redaction and private-file helpers shared across ai-cli.

Two problems this solves:

1. The audit log stores every executed command verbatim. Commands routinely
   carry credentials (`mysql -p hunter2`, `curl -H "Authorization: Bearer ..."`,
   `export AWS_SECRET_ACCESS_KEY=...`), so the log became a secret store with
   looser permissions than the secrets themselves.
2. Files written under ~/.ai-cli were created with the process umask (usually
   022), leaving the audit trail, permission grants and session history
   world-readable on multi-user machines.
"""

import os
import re
from pathlib import Path

# A replacement that is obviously not a real value.
MASK = "***REDACTED***"

# name=value, name: value, and --name=value forms where the name looks secret.
_SECRET_NAME = (
    r"pass(?:word|wd|phrase)?|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|"
    r"private[_-]?key|auth|credential|session[_-]?id|cookie|bearer|"
    r"aws[_-]?(?:access[_-]?key|secret[_-]?key)|gcp[_-]?(?:key|credentials)|"
    r"ssh[_-]?(?:key|pass)|pgp[_-]?(?:key|pass)|jwt|oauth|refresh[_-]?token"
)
_KV_RE = re.compile(
    rf"(?i)\b([A-Za-z0-9_.-]*(?:{_SECRET_NAME})[A-Za-z0-9_.-]*)(\s*[=:]\s*)"
    r"(\"[^\"]*\"|'[^']*'|[^\s;&|]+)"
)
# `-pVALUE` / `--password VALUE` / `-p VALUE` / `-H "Authorization: Bearer x"`.
# The replacement preserves the separator so `--password=x -e` stays spaced.
_FLAG_RE = re.compile(
    rf"(?i)(\s(?:--?(?:{_SECRET_NAME}))(\s+|\s*=\s*))(\"[^\"]*\"|'[^']*'|[^\s;&|]+)"
)
# Authorization headers and bearer tokens anywhere.
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9._~+/=-]{8,})")
# scheme://user:password@host and scheme://token@host
_URL_CRED_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]+:)([^@\s/]+)(@)")
_URL_TOKEN_RE = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)([A-Za-z0-9._~+/=-]{16,})(@)")
# SSH private keys
_SSH_KEY_RE = re.compile(
    r"-----BEGIN (?:RSA|DSA|EC|OPENSSH) PRIVATE KEY-----.*?-----END (?:RSA|DSA|EC|OPENSSH) PRIVATE KEY-----",
    re.DOTALL,
)
# PEM private key blocks (possibly multi-line).
_PEM_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
# Environment variable assignments with secrets
_ENV_SECRET_RE = re.compile(
    rf"(?i)(?:^|\s)(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*={_SECRET_NAME})(\s*=\s*)(\"[^\"]*\"|'[^']*'|[^\s;&|]+)"
)
# Generic base64-like tokens (JWT, API keys, etc.)
_BASE64_TOKEN_RE = re.compile(r"(?i)\b([A-Za-z0-9+/]{32,}={0,2})\b")


def redact(text: str, max_len: int | None = None) -> str:
    """Return `text` with credential-like values masked.

    Best effort: it targets the shapes secrets take on a command line. It
    never returns the original value once matched.
    """
    if not text:
        return text
    out = _SSH_KEY_RE.sub(f"-----BEGIN PRIVATE KEY-----{MASK}-----END PRIVATE KEY-----", text)
    out = _PEM_RE.sub(f"-----BEGIN PRIVATE KEY-----{MASK}-----END PRIVATE KEY-----", out)
    out = _BEARER_RE.sub(lambda m: m.group(1) + MASK, out)
    out = _URL_CRED_RE.sub(lambda m: m.group(1) + MASK + m.group(3), out)
    out = _URL_TOKEN_RE.sub(lambda m: m.group(1) + MASK + m.group(3), out)
    out = _FLAG_RE.sub(lambda m: m.group(1) + m.group(2) + MASK, out)
    out = _ENV_SECRET_RE.sub(lambda m: m.group(1) + m.group(2) + MASK, out)
    # `-p hunter2` (mysql's bare -p with a space). Scoped to mysql so that
    # `grep -p pattern` and friends are left untouched.
    out = re.sub(
        r"(?i)(\bmysql\b[^;&|]*?\s-p)(\s+)('\"[^'\"]*'\"|[^\s;&|-][^\s;&|]*)",
        lambda m: m.group(1) + m.group(2) + MASK,
        out,
    )
    out = re.sub(
        r"(?i)(\bmysql\b[^;&|]*?\s-p)(['\"]?)([^\s;&|'\"]+)\2",
        lambda m: m.group(1) + m.group(2) + MASK + m.group(2),
        out,
    )
    out = _KV_RE.sub(
        lambda m: m.group(0) if m.group(3).strip("\"'") == MASK
        else m.group(1) + m.group(2) + MASK,
        out,
    )
    # Generic base64-like tokens (only if not already masked)
    out = _BASE64_TOKEN_RE.sub(
        lambda m: MASK if m.group(1) != MASK else m.group(0),
        out,
    )
    # A value already masked must not be masked twice. Keep one separator so
    # `--password=x -e` does not collapse into `--password=x-e`.
    out = re.sub(rf"(?:{re.escape(MASK)}\s*)+{re.escape(MASK)}", MASK, out)
    out = re.sub(rf"{re.escape(MASK)}(?=\S)", MASK + " ", out)
    # Undo the separator restore when the mask sits inside quotes.
    out = re.sub(rf"(['\"]){re.escape(MASK)} ([^'\"]*)\1", lambda m: m.group(1) + MASK + m.group(2) + m.group(1), out)
    # A mask that ends a quoted string must not leave a trailing space.
    out = re.sub(rf"({re.escape(MASK)}) +(['\"])", r"\1\2", out)
    if max_len is not None and len(out) > max_len:
        out = out[:max_len] + "..."
    return out


def write_private(path: Path | str, text: str, mode: int = 0o600) -> Path:
    """Write `text` to `path` so it is never readable by other users.

    The file is created with the target mode *before* any bytes are written,
    so there is no window where a secret sits in a 0644 file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, path)
    try:
        os.chmod(path, mode)
    except OSError:
        pass
    return path


def tighten(path: Path | str, mode: int = 0o600) -> None:
    """Best-effort chmod, used to repair files created by older versions."""
    try:
        target = Path(path)
        if target.exists() and (target.stat().st_mode & 0o077) != 0:
            os.chmod(target, mode)
    except OSError:
        pass
