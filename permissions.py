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
    """Grant read/write to system folders; /home stays read-only.

    The user still needs OS permissions. Grant a specific home directory
    explicitly with `ai grant ~/projects write`.
    """
    data = _load()
    data["system"] = True
    for p in ("/etc", "/usr", "/var", "/root", "/opt", "/srv"):
        if p not in data["read"]:
            data["read"].append(p)
        if p not in data["write"]:
            data["write"].append(p)
    if "/home" not in data["read"]:
        data["read"].append("/home")
    _save(data)
    return data


def is_granted(path: str, kind: str = "read") -> bool:
    data = _load()
    # `system` is only a marker set by grant_system(); the explicit paths it
    # adds are what grant access. A bare flag must not grant every path.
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
_WRAPPERS = {"sudo", "doas", "command", "exec", "nohup", "time", "env", "builtin"}
_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SAFE_DEVICES = {
    "/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty",
    "/dev/zero", "/dev/random", "/dev/urandom",
}
_REDIRECT_RE = re.compile(r"(?:^|[\s;&|])\d?>>?\s*([^\s;&|]+)")


def split_segments(command: str) -> list:
    return [part for part in re.split(r"&&|\|\||;|\||\n", command) if part.strip()]


def _tokens(segment: str) -> list:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def segment_spec(segment: str) -> tuple:
    """Return (base command, args) while skipping leading sudo/env wrappers.

    Wrapper options with values (e.g. `sudo -u user`) are not interpreted;
    this is a best-effort parse, not a shell.
    """
    tokens = _tokens(segment)
    index = 0
    while index < len(tokens) and (
        tokens[index] in _WRAPPERS or _ENV_ASSIGN.match(tokens[index])
    ):
        index += 1
    if index >= len(tokens):
        return "", []
    return os.path.basename(tokens[index]), tokens[index + 1:]


def _expand_path(token: str) -> str:
    value = os.path.expandvars(os.path.expanduser(token.strip("\"'")))
    if not os.path.isabs(value):
        value = os.path.abspath(value)
    return value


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


def check_command(command: str) -> dict:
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
