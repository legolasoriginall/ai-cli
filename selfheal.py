"""Self-healing reasoning layer for ai-cli.

Analyzes failed command output, categorizes the error, and proposes a
concrete fix command. Pure stdlib, no network, no model calls — it is a
deterministic reasoning layer that runs *between* autopilot steps so the
agent can self-correct without asking the user.

Usage:
    from selfheal import heal
    fix = heal("rm /nonexistent", "rm: cannot remove '/nonexistent': No such file or directory", context)
    # fix.command == "ls -la /nonexistent 2>&1 || true"
    # fix.reason == "path /nonexistent does not exist; verify before operating on it"

CLI:
    ai fix "rm /nonexistent"   # analyze and print a fix
    ai fix --last              # fix the last failed command from the audit log
    ai fix <cmd> --last        # use <cmd>, but error from last audit-log failure
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass

import audit

try:
    import autopilot
except ImportError:  # pragma: no cover - autopilot ships with ai-cli
    autopilot = None


@dataclass
class HealResult:
    """One proposed fix for a failed command."""

    command: str | None       # the fix command to run, or None if no fix known
    reason: str               # human-readable explanation
    confidence: float         # 0.0 - 1.0
    category: str             # e.g. "permission", "not-found", "syntax", "timeout"


# ---------------------------------------------------------------------------
# error categorization
# ---------------------------------------------------------------------------

def _categorize(command: str, error: str) -> str:
    e = error.lower()
    if "permission denied" in e or "eacces" in e:
        return "permission"
    if "command not found" in e:
        return "command-not-found"
    if "no such file or directory" in e or "not found" in e:
        return "not-found"
    if "module not found" in e or "import error" in e or "no module named" in e:
        return "module-not-found"
    if "address already in use" in e or "port is already in use" in e:
        return "address-in-use"
    if "no space left" in e or "disk full" in e:
        return "disk-full"
    if "not a git repository" in e or "not a git repo" in e:
        return "git-not-repo"
    if "syntax error" in e or "unexpected" in e:
        return "syntax"
    if "timed out" in e or "timeout" in e:
        return "timeout"
    if "connection refused" in e or "network unreachable" in e:
        return "network"
    if "exit" in e and ("127" in e or "126" in e):
        return "command-not-found"
    return "unknown"


# ---------------------------------------------------------------------------
# fix strategies
# ---------------------------------------------------------------------------

def _fix_permission(command: str, error: str) -> HealResult | None:
    """Permission denied -> check grant, suggest grant or sudo-free alternative."""
    m = re.search(r"cannot (?:access|open|remove|write) ['\"]([^'\"]+)['\"]", error)
    path = m.group(1) if m else ""
    if path:
        return HealResult(
            command=f"ai grant {path} write",
            reason=f"path {path} is not writable; grant write permission first",
            confidence=0.8,
            category="permission",
        )
    return HealResult(
        command="",
        reason="permission denied; run with fewer privileges or grant the path",
        confidence=0.5,
        category="permission",
    )


def _fix_not_found(command: str, error: str) -> HealResult | None:
    """No such file or directory -> verify path exists first."""
    m = re.search(r"['\"]([^'\"]+)['\"]", error)
    path = m.group(1) if m else ""
    if path:
        return HealResult(
            command=f"ls -la {path} 2>&1 || true",
            reason=f"path {path} does not exist; verify before operating on it",
            confidence=0.85,
            category="not-found",
        )
    return HealResult(
        command="",
        reason="path not found; check the path spelling",
        confidence=0.5,
        category="not-found",
    )


def _fix_command_not_found(command: str, error: str) -> HealResult | None:
    """Command not found -> suggest installing or using full path."""
    first_word = command.split()[0] if command.split() else ""
    if first_word:
        return HealResult(
            command=f"which {first_word} || apt list --installed 2>/dev/null | grep {first_word}",
            reason=f"command {first_word} is not installed or not in PATH",
            confidence=0.7,
            category="command-not-found",
        )
    return None


def _fix_syntax(command: str, error: str) -> HealResult | None:
    """Syntax error -> suggest checking quotes / escaping."""
    return HealResult(
        command="",
        reason="syntax error in command; check quotes, escaping, and special characters",
        confidence=0.4,
        category="syntax",
    )


def _fix_timeout(command: str, error: str) -> HealResult | None:
    """Timeout -> suggest adding --timeout or running in background."""
    return HealResult(
        command=f"timeout 30 {command}",
        reason="command timed out; retry with a shorter timeout or run in background",
        confidence=0.6,
        category="timeout",
    )


def _fix_network(command: str, error: str) -> HealResult | None:
    """Network error -> suggest checking DNS / connectivity."""
    return HealResult(
        command="ping -c 2 1.1.1.1 && curl -sI --max-time 5 https://example.com",
        reason="network unreachable; verify DNS and external connectivity",
        confidence=0.6,
        category="network",
    )


def _fix_module_not_found(command: str, error: str) -> HealResult | None:
    """ModuleNotFoundError / ImportError -> suggest installing the missing module."""
    e = error.lower()
    m = re.search(r"(?:no module named|import error|module not found)[:\s]+['\"]([^'\"]+)['\"]", e)
    module = m.group(1) if m else ""
    if module:
        return HealResult(
            command=f"pip install {module}",
            reason=f"Python module '{module}' is not installed; install it with pip",
            confidence=0.8,
            category="module-not-found",
        )
    return HealResult(
        command="",
        reason="module not found; check the import name and install it with pip",
        confidence=0.5,
        category="module-not-found",
    )


def _fix_address_in_use(command: str, error: str) -> HealResult | None:
    """Address already in use -> suggest killing the process or changing the port."""
    e = error.lower()
    m = re.search(r"(?:address already in use|port is already in use)[^\d]*(\d+)", e)
    port = m.group(1) if m else ""
    if port:
        return HealResult(
            command=f"ss -tlnp | grep :{port} || true",
            reason=f"port {port} is already in use; find and stop the process, or use a different port",
            confidence=0.75,
            category="address-in-use",
        )
    return HealResult(
        command="",
        reason="address already in use; stop the conflicting process or change the port",
        confidence=0.5,
        category="address-in-use",
    )


def _fix_disk_full(command: str, error: str) -> HealResult | None:
    """No space left on device -> suggest cleaning up disk space."""
    return HealResult(
        command="df -h | sort -hr -k5 | head -10",
        reason="disk is full; check which filesystem is full and free up space",
        confidence=0.8,
        category="disk-full",
    )


def _fix_git_not_repo(command: str, error: str) -> HealResult | None:
    """Not a git repository -> suggest git init or correct path."""
    return HealResult(
        command="git init || true",
        reason="not a git repository; run 'git init' here or change to a git repository",
        confidence=0.7,
        category="git-not-repo",
    )


_STRATEGIES = {
    "permission": _fix_permission,
    "not-found": _fix_not_found,
    "command-not-found": _fix_command_not_found,
    "syntax": _fix_syntax,
    "timeout": _fix_timeout,
    "network": _fix_network,
    "module-not-found": _fix_module_not_found,
    "address-in-use": _fix_address_in_use,
    "disk-full": _fix_disk_full,
    "git-not-repo": _fix_git_not_repo,
}


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def heal(command: str, error: str, context: str = "") -> HealResult:
    """Analyze a failed command and propose a fix.

    Returns a HealResult with ``command=None`` when no automated fix is known;
    the caller should then ask the model or user what to do next.
    """
    category = _categorize(command, error)
    strategy = _STRATEGIES.get(category)
    if strategy is None:
        return HealResult(
            command=None,
            reason=f"unrecognized error category ({category}); no automated fix",
            confidence=0.0,
            category=category,
        )
    result = strategy(command, error)
    result.category = category
    return result


def apply_fix(command: str, error: str, context: str = "", assume_yes: bool = False,
              confirmer=None, timeout: int = 60) -> HealResult | None:
    """Analyze a failure, propose a fix, and execute it if allowed.

    Returns the HealResult if a fix was attempted, or None if no fix known.
    The fix command runs through ``autopilot.evaluate`` so permission gates
    and dangerous-command confirmation still apply.
    """
    result = heal(command, error, context)
    if result.command is None or not result.command.strip():
        return result

    # Safety: the fix still goes through the same gate as any other command.
    if autopilot is None:
        return result
    decision = autopilot.evaluate(result.command, assume_yes=assume_yes, confirmer=confirmer)
    if not decision.allowed:
        audit.record(
            "blocked", result.command, ok=False, session="selfheal",
            meta={"reason": decision.reason, "original": command},
        )
        result.command = None  # signal: fix was blocked
        result.reason += f" (blocked: {decision.reason})"
        return result

    audit.record("allow", result.command, session="selfheal",
                 meta={"reason": result.reason, "original": command})
    output, code = autopilot.run_command(result.command, timeout)
    autopilot.audit.record(
        "shell", result.command, ok=(code == 0), session="selfheal",
        meta={"step": 0, "exit": code, "output": output[:500]},
    )
    result.reason += f" (exit={code}, output={output[:200]!r})"
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_selfheal(argv: list) -> int:
    """ai fix <command> [--error TEXT] [--assume-yes] [--last]"""
    if not argv:
        print("usage: ai fix <command> [--error TEXT] [--assume-yes] [--last]", file=sys.stderr)
        return 2
    command = error = ""
    assume_yes = use_last = False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--error" and i + 1 < len(argv):
            error = argv[i + 1]; i += 2
        elif a == "--assume-yes":
            assume_yes = True; i += 1
        elif a == "--last":
            use_last = True; i += 1
        else:
            command = a; i += 1
    if use_last or not error:
        try:
            log = audit.AUDIT_FILE.read_text(encoding="utf-8") if audit.AUDIT_FILE.exists() else ""
            lines = [l for l in log.splitlines() if '"action": "shell"' in l and '"ok": false' in l]
            if lines:
                last = json.loads(lines[-1])
                if use_last:
                    command = last.get("detail", command)
                if not error:
                    error = last.get("meta", {}).get("output", "")
        except Exception:  # noqa: BLE001
            pass
    if not command:
        print("usage: ai fix <command> [--error TEXT] [--assume-yes] [--last]", file=sys.stderr)
        return 2
    result = heal(command, error)
    print(f"category: {result.category}")
    print(f"confidence: {result.confidence:.2f}")
    print(f"reason: {result.reason}")
    if result.command:
        print(f"fix: {result.command}")
        if assume_yes:
            applied = apply_fix(command, error, assume_yes=True)
            print(f"applied: {applied is not None and applied.command is not None}")
    else:
        print("fix: none (no automated fix known)")
    return 0


__all__ = ["HealResult", "heal", "apply_fix", "cmd_selfheal"]
