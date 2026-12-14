"""Explicit filesystem permissions for ai-cli.

The user grants access to specific paths. The agent (especially `ai auto`)
should respect these grants for reading/writing, while noting that ultimate
access is still governed by OS permissions for the running user.

Permissions file: ~/.ai-cli/permissions.json
"""

import json
import os
import re
import shlex
from pathlib import Path
from typing import TypedDict

from redaction import write_private

PERMS_FILE = Path(
    os.environ.get(
        "AI_PERMS_FILE",
        os.path.expanduser("~/.ai-cli/permissions.json"),
    )
)


def _load() -> dict[str, list[str] | bool]:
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


def _save(data: dict[str, list[str] | bool]) -> None:
    # Grants describe which paths the agent may touch; keep them owner-only.
    write_private(PERMS_FILE, json.dumps(data, indent=2), mode=0o600)


def _paths(data: dict[str, list[str] | bool], kind: str) -> list[str]:
    """Normalised path list for `kind`, written back so appends persist.

    A hand-edited or corrupt permissions file may hold a non-list (or
    non-string entries) under a kind; treat that as "no paths" instead of
    crashing on `in`/append against a bool.
    """
    raw = data.get(kind)
    # Resolve every entry so grants and checks compare canonical paths:
    # on systems with symlinked prefixes (macOS /tmp -> /private/tmp,
    # /etc -> /private/etc) an unresolved grant would never match a
    # resolved query path.
    paths = [str(Path(p).expanduser().resolve()) for p in raw if isinstance(p, str)] if isinstance(raw, list) else []
    data[kind] = paths
    return paths


def _summary(path: str) -> dict[str, str | bool]:
    resolved = str(Path(path).expanduser().resolve())
    return {
        "path": resolved,
        "read": is_granted(resolved, "read"),
        "write": is_granted(resolved, "write"),
    }


def grant(path: str, kind: str = "read") -> dict[str, str | bool]:
    data = _load()
    resolved = str(Path(path).expanduser().resolve())
    if kind in ("read", "rw", "all"):
        read_paths = _paths(data, "read")
        if resolved not in read_paths:
            read_paths.append(resolved)
    if kind in ("write", "rw", "all"):
        write_paths = _paths(data, "write")
        if resolved not in write_paths:
            write_paths.append(resolved)
    _save(data)
    return _summary(resolved)


def revoke(path: str) -> dict[str, str | bool]:
    data = _load()
    resolved = str(Path(path).expanduser().resolve())
    data["read"] = [p for p in _paths(data, "read") if p != resolved]
    data["write"] = [p for p in _paths(data, "write") if p != resolved]
    _save(data)
    return {
        "path": resolved,
        "read": False,
        "write": False,
    }


def grant_system() -> dict[str, list[str] | bool]:
    """Grant read/write to system folders; /home stays read-only.

    The user still needs OS permissions. Grant a specific home directory
    explicitly with `ai grant ~/projects write`.
    """
    data = _load()
    data["system"] = True
    read_paths = _paths(data, "read")
    write_paths = _paths(data, "write")
    for p in ("/etc", "/usr", "/var", "/root", "/opt", "/srv"):
        if p not in read_paths:
            read_paths.append(p)
        if p not in write_paths:
            write_paths.append(p)
    if "/home" not in read_paths:
        read_paths.append("/home")
    _save(data)
    return data


def is_granted(path: str, kind: str = "read") -> bool:
    data = _load()
    # `system` is only a marker set by grant_system(); the explicit paths it
    # adds are what grant access. A bare flag must not grant every path.
    resolved = str(Path(path).expanduser().resolve())
    target = _paths(data, "write" if kind == "write" else "read")
    # grant covers the path itself or any descendant
    for granted in target:
        if resolved == granted or resolved.startswith(granted.rstrip("/") + "/"):
            return True
    return False


def list_permissions() -> dict[str, object]:
    data = _load()
    read_paths = _paths(data, "read")
    write_paths = _paths(data, "write")
    paths = set(read_paths) | set(write_paths)
    out: dict[str, object] = {}
    for p in paths:
        out[p] = {
            "read": p in read_paths,
            "write": p in write_paths,
        }
    out["system"] = bool(data.get("system", False))
    return out


def os_access(path: str, mode: int = os.R_OK) -> bool:
    """Check real OS-level access for the current user."""
    return os.access(str(Path(path).expanduser()), mode)


# ---------- Shell command policy (used by autopilot) ----------

# cp/mv/ln/install are handled separately (source=read, destination=write),
# and dd is handled through its if=/of= operands.
_WRITE_COMMANDS = {
    "chmod", "chown", "chgrp", "curl", "mkdir", "rm", "rmdir", "shred", "tee",
    "touch", "truncate", "unlink", "rsync", "wget",
}
# curl/wget write with -o/-O/-P; classifying their paths as writes is
# conservative and keeps downloads from slipping through a read-only grant.
_COPY_COMMANDS = {"cp", "mv", "ln", "install"}
_BARE_PATH_COMMANDS = {"rm", "rmdir", "mkdir", "touch", "unlink", "shred", "tee"}
_WRAPPERS = {"sudo", "doas", "command", "exec", "nohup", "time",
             "env", "builtin", "timeout", "nice", "ionice", "stdbuf"}
# Wrappers whose first non-flag argument is a duration/priority, not the command.
_WRAPPER_ARG_WRAPPERS = {"timeout", "nice", "ionice", "stdbuf"}
_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SAFE_DEVICES = {
    "/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty",
    "/dev/zero", "/dev/random", "/dev/urandom",
}
_REDIRECT_RE = re.compile(r"(?:^|[\s;&|])\d?>>?\s*([^\s;&|]+)")


def split_segments(command: str) -> list[str]:
    """Split on shell control operators, ignoring those inside quotes.

    A naive split on ';' breaks `python3 -c "a; b"` into two fragments, which
    hides the code from the path scanner. Quotes are tracked so only real
    operators split.
    """
    parts = []
    current = []
    quote = ""
    index = 0
    length = len(command)
    while index < length:
        char = command[index]
        if quote:
            current.append(char)
            if char == "\\" and index + 1 < length:
                current.append(command[index + 1])
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            current.append(char)
            index += 1
            continue
        # Two-character operators first.
        pair = command[index:index + 2]
        if pair in ("&&", "||"):
            parts.append("".join(current))
            current = []
            index += 2
            continue
        if char in (";", "|", "\n"):
            parts.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    parts.append("".join(current))
    return [part for part in parts if part.strip()]


def _tokens(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def segment_spec(segment: str) -> tuple[str, list[str]]:
    """Return (base command, args) while skipping leading sudo/env wrappers.

    Wrapper options with values (e.g. `sudo -u user`, `timeout 5 cmd`) are
    skipped so the real command is what gets inspected. This is a best-effort
    parse, not a shell.
    """
    tokens = _tokens(segment)
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if _ENV_ASSIGN.match(token):
            index += 1
            continue
        if token in _WRAPPERS:
            wrapper = token
            index += 1
            # Skip the wrapper's own flags and, for timeout/nice/ionice/stdbuf,
            # the operand that belongs to the wrapper rather than the command.
            skipped_operand = False
            while index < len(tokens) and tokens[index].startswith("-"):
                index += 1
            if wrapper in _WRAPPER_ARG_WRAPPERS and index < len(tokens) and not skipped_operand:
                index += 1  # duration / priority value
            continue
        break
    if index >= len(tokens):
        return "", []
    return os.path.basename(tokens[index]), tokens[index + 1:]


def _expand_path(token: str) -> str:
    value = os.path.expandvars(os.path.expanduser(token.strip("\"'")))
    if not os.path.isabs(value):
        value = os.path.abspath(value)
    # Resolve symlinks so command paths compare equal to resolved grants
    # (and a symlinked path cannot smuggle an ungranted target past).
    return str(Path(value).resolve())


def _path_candidate(token: str, *, allow_bare: bool) -> str | None:
    """Return a path candidate, or None when the token is a flag/literal."""
    if not token or token == "--" or "://" in token:
        return None
    if token[0] in "<>&":
        return None
    if token.startswith("-"):
        if "=" not in token:
            return None
        token = token.split("=", 1)[1]
        # `--preserve=mode` and friends are values, not paths; only keep
        # flag values that actually look like paths.
        if not token or ("/" not in token and not token.startswith(("~", "$"))):
            return None
    elif "=" in token:
        # NAME=value, dd's if=/of=, etc. (dd is handled by the caller).
        return None
    if not token:
        return None
    if token.startswith("$"):
        expanded = os.path.expandvars(token)
        if expanded == token:
            return None  # unresolved variable, not a path
        token = expanded
    if token.startswith(("/", "~")):
        return token
    if "/" in token:
        return token
    return token if allow_bare else None


# Interpreters can read and write any path from a string literal, so the path
# scanner alone cannot see what they touch.
_INTERPRETER_RE = re.compile(
    r"\b(?:python[0-9.]*|perl|ruby|node|php|lua|awk|gawk)\b"
)
_INLINE_CODE_FLAG = re.compile(r"(?:^|\s)-[a-zA-Z]*[ce](?:\s|$)")
# Absolute paths inside quotes, and file:// URLs, wherever they appear.
_QUOTED_PATH_RE = re.compile(r"(['\"])(/[^'\"]{2,})\1")
_FILE_URL_RE = re.compile(r"file://([^\s'\"|;&]+)")


def _interpreter_paths(segment: str) -> list[tuple[str, str]]:
    """Paths an interpreter one-liner can reach, as (path, kind) pairs.

    Scans the raw segment, not the tokenized args: `shlex` strips the quotes
    that make a path literal recognizable.

    Deliberately coarse: when inline code is present every absolute path in it
    is treated as *both* a read and a write. That over-blocks rather than
    under-blocks, which is the correct direction for a security control.
    """
    if not _INTERPRETER_RE.search(segment) or not _INLINE_CODE_FLAG.search(segment):
        return []
    checks = []
    # Single-quoted, double-quoted, and bare absolute paths (perl's open(F,/x)).
    for match in re.finditer(r"(['\"])(/[^'\"]{2,})\1", segment):
        value = match.group(2)
        checks.append((_expand_path(value), "read"))
        checks.append((_expand_path(value), "write"))
    # Bare /abs/path tokens that are not part of the interpreter invocation
    # itself (e.g. the script name in `python3 script.py` stays relative).
    for match in re.finditer(r"(?<![\w'\"=])(/[A-Za-z0-9_./-]{2,})", segment):
        value = match.group(1).rstrip(".,)")
        checks.append((_expand_path(value), "read"))
    return checks


class CommandPolicy(TypedDict):
    ok: bool
    enforced: bool
    violations: list[dict[str, str]]


def check_command(command: str) -> CommandPolicy:
    """Check a shell command against the user's granted paths.

    Enforcement is opt-in: when no permissions file exists, nothing is
    restricted (backwards compatible). Once the user grants or revokes any
    path, the paths this parser recognizes must be granted for the matching
    kind (read/write).

    This is a best-effort static check, not a shell sandbox. It does not follow
    `cd`, variable indirection, command substitution, `bash -c`, scripts, or
    programs that write files internally; OS permissions remain the real
    boundary. Dangerous-command confirmation is handled separately.
    """
    if not PERMS_FILE.exists():
        return {"ok": True, "enforced": False, "violations": []}

    checks: list[tuple[str, str]] = []
    for segment in split_segments(command):
        base, args = segment_spec(segment)
        redirect_paths = set()
        for match in _REDIRECT_RE.finditer(segment):
            target = match.group(1).strip("\"'")
            if target and not target.startswith("&"):
                redirect_paths.add(_expand_path(target))

        if base == "dd":
            for arg in args:
                if arg.startswith("if="):
                    checks.append((_expand_path(arg[3:]), "read"))
                elif arg.startswith("of="):
                    checks.append((_expand_path(arg[3:]), "write"))
            checks.extend((path, "write") for path in redirect_paths)
            continue

        write_cmd = base in _WRITE_COMMANDS or (
            base == "sed"
            and any(
                arg == "--in-place"
                or arg.startswith("--in-place=")
                or arg.startswith("-i")
                for arg in args
            )
        )
        allow_bare = base in _BARE_PATH_COMMANDS or base in ("cp", "mv", "ln")

        paths = []
        for arg in args:
            candidate = _path_candidate(arg, allow_bare=allow_bare)
            if candidate is None:
                continue
            path = _expand_path(candidate)
            if path not in redirect_paths:
                paths.append(path)

        if base in _COPY_COMMANDS:
            if len(paths) >= 2:
                checks.extend((path, "read") for path in paths[:-1])
                checks.append((paths[-1], "write"))
            elif paths:
                checks.append((paths[0], "read"))
        else:
            kind = "write" if write_cmd else "read"
            checks.extend((path, kind) for path in paths)

        checks.extend((path, "write") for path in redirect_paths)

        # file:///etc/shadow reads a local file through a URL: curl and wget
        # otherwise look like network commands with no filesystem effect.
        if base in ("curl", "wget"):
            for match in _FILE_URL_RE.finditer(segment):
                checks.append((_expand_path(match.group(1)), "read"))

        # python3 -c '...' / perl -e '...' reach paths the argument scanner
        # cannot see; treat every absolute path in the code as read+write.
        checks.extend(_interpreter_paths(segment))

    violations = []
    seen = set()
    for path, kind in checks:
        if path in _SAFE_DEVICES:
            continue
        key = (path, kind)
        if key in seen:
            continue
        seen.add(key)
        if not is_granted(path, kind):
            violations.append({"path": path, "kind": kind})
    return {"ok": not violations, "enforced": True, "violations": violations}
