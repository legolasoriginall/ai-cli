"""Tests for the self-healing reasoning layer (selfheal.py).

Pure-stdlib, no network, no model required. The apply_fix path runs fixes
through autopilot.evaluate(), so tests monkeypatch the permissions file and
autopilot's run_command rather than executing anything real.
"""

import json

import autopilot as ap
import selfheal


# ---------------------------------------------------------------------------
# categorization
# ---------------------------------------------------------------------------

import pytest


@pytest.mark.parametrize(
    "error,category",
    [
        ("permission denied", "permission"),
        ("eacces", "permission"),
        ("no such file or directory", "not-found"),
        ("not found", "not-found"),
        ("command not found", "command-not-found"),
        ("bash: nosuch: command not found", "command-not-found"),
        ("exit: command not found", "command-not-found"),
        ("Exit 127", "command-not-found"),
        ("exit status 126", "command-not-found"),
        ("syntax error", "syntax"),
        ("unexpected token near", "syntax"),
        ("timed out", "timeout"),
        ("command timed out", "timeout"),
        ("connection refused", "network"),
        ("network unreachable", "network"),
        ("no module named 'requests'", "module-not-found"),
        ("ModuleNotFoundError: No module named 'yaml'", "module-not-found"),
        ("import error: no module named foo", "module-not-found"),
        ("address already in use", "address-in-use"),
        ("port is already in use: 8080", "address-in-use"),
        ("no space left on device", "disk-full"),
        ("disk full", "disk-full"),
        ("not a git repository", "git-not-repo"),
        ("not a git repo", "git-not-repo"),
        ("totally unknown error", "unknown"),
    ],
)
def test_categorize(error, category):
    assert selfheal._categorize("any cmd", error) == category


# ---------------------------------------------------------------------------
# fix strategies
# ---------------------------------------------------------------------------

def test_fix_permission_quoted_path():
    result = selfheal._fix_permission("rm /root/secret", "cannot remove '/root/secret'")
    assert result.command == "ai grant /root/secret write"
    assert result.category == "permission"
    assert result.confidence == 0.8


def test_fix_not_found_quoted_path():
    result = selfheal._fix_not_found("rm x", "cannot remove 'missing': No such file or directory")
    assert result.command == "ls -la missing 2>&1 || true"
    assert result.category == "not-found"
    assert result.confidence == 0.85


def test_fix_command_not_found():
    result = selfheal._fix_command_not_found("npm install", "npm: command not found")
    assert result.command == "which npm || apt list --installed 2>/dev/null | grep npm"
    assert result.category == "command-not-found"


def test_fix_timeout():
    result = selfheal._fix_timeout("sleep 100", "timed out after 60s")
    assert result.command == "timeout 30 sleep 100"
    assert result.category == "timeout"


def test_fix_syntax_has_no_command():
    result = selfheal._fix_syntax("for do", "syntax error")
    assert result.command == ""
    assert result.category == "syntax"


# ---------------------------------------------------------------------------
# heal()
# ---------------------------------------------------------------------------

def test_heal_returns_proposal_for_known_category():
    result = selfheal.heal("rm /root/secret", "cannot remove '/root/secret': Permission denied")
    assert result.command == "ai grant /root/secret write"
    assert result.category == "permission"


def test_heal_no_command_for_unknown_error():
    result = selfheal.heal("do thing", "magic smoke appeared")
    assert result.command is None
    assert result.category == "unknown"
    assert result.confidence == 0.0


def test_heal_module_not_found():
    result = selfheal.heal("python3 script.py", "ModuleNotFoundError: No module named 'requests'")
    assert result.command == "pip install requests"
    assert result.category == "module-not-found"
    assert result.confidence == 0.8


def test_heal_address_in_use():
    result = selfheal.heal("python3 server.py", "address already in use: 8080")
    assert result.command == "ss -tlnp | grep :8080 || true"
    assert result.category == "address-in-use"
    assert result.confidence == 0.75


def test_heal_disk_full():
    result = selfheal.heal("cp file /mnt/", "no space left on device")
    assert result.command == "df -h | sort -hr -k5 | head -10"
    assert result.category == "disk-full"
    assert result.confidence == 0.8


def test_heal_git_not_repo():
    result = selfheal.heal("git status", "not a git repository")
    assert result.command == "git init || true"
    assert result.category == "git-not-repo"
    assert result.confidence == 0.7


# ---------------------------------------------------------------------------
# apply_fix() — runs through autopilot.evaluate() + run_command
# ---------------------------------------------------------------------------

def test_apply_fix_executes_proposed_fix(tmp_path, monkeypatch):
    """A proposed fix runs through the gate and run_command; result reports exit/output."""
    import audit

    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")
    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    monkeypatch.setattr(ap, "run_command", lambda command, timeout=60: ("FIX_OUTPUT", 0))

    result = selfheal.apply_fix(
        "rm missing-file", "rm: cannot remove 'missing-file': No such file or directory",
        assume_yes=True,
    )

    assert result.command == "ls -la missing-file 2>&1 || true"
    assert result.category == "not-found"
    assert "(exit=0" in result.reason and "FIX_OUTPUT" in result.reason

    lines = audit_log.read_text(encoding="utf-8").splitlines()
    assert any('"action": "allow"' in line and '"session": "selfheal"' in line for line in lines)
    assert any('"action": "shell"' in line and '"session": "selfheal"' in line for line in lines)


def test_apply_fix_blocked_by_gate(tmp_path, monkeypatch):
    """A fix that fails permissions or confirmation is blocked, command=None."""
    import audit

    perms = tmp_path / "permissions.json"
    perms.write_text(json.dumps({"read": [], "write": [], "system": False}), encoding="utf-8")
    monkeypatch.setattr(ap.permissions, "PERMS_FILE", perms)
    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)

    result = selfheal.apply_fix(
        "rm /etc/shadow", "rm: cannot remove '/etc/shadow': No such file or directory",
    )

    assert result.command is None
    assert result.category == "not-found"
    assert "blocked" in result.reason
    assert any('"action": "blocked"' in line for line in audit_log.read_text(encoding="utf-8").splitlines())


def test_apply_fix_no_fix_for_unknown_error():
    result = selfheal.apply_fix("do thing", "magic smoke appeared")
    assert result.command is None
    assert result.category == "unknown"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def test_cmd_selfheal_prints_fix(capsys):
    selfheal.cmd_selfheal(
        ["cat missing", "--error", "cat: 'missing': No such file or directory"],
    )
    out = capsys.readouterr().out
    assert "category: not-found" in out
    assert "fix: ls -la missing 2>&1 || true" in out


def test_cmd_selfheal_no_command_errors_out(capsys):
    assert selfheal.cmd_selfheal([]) == 2
    assert "usage" in capsys.readouterr().err


def test_cmd_selfheal_last_uses_audit_log(tmp_path, capsys, monkeypatch):
    """ai fix --last reads command and error from the last failed shell audit entry."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    audit_log.write_text(
        '{"action": "shell", "detail": "cat missing", "ok": false, "session": "s", '
        '"meta": {"step": 1, "exit": 1, "output": "cat: '"'"'missing'"'"': No such file or directory"}}\n',
        encoding="utf-8",
    )

    selfheal.cmd_selfheal(["--last"])
    out = capsys.readouterr().out
    assert "category: not-found" in out
    assert "fix: ls -la missing 2>&1 || true" in out


def test_cmd_selfheal_last_overrides_command(tmp_path, capsys, monkeypatch):
    """ai fix <cmd> --last uses the audit log's command, not the provided one."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    audit_log.write_text(
        '{"action": "shell", "detail": "rm /root/secret", "ok": false, "session": "s", '
        '"meta": {"step": 1, "exit": 1, "output": "rm: cannot remove '"'"'/root/secret'"'"': Permission denied"}}\n',
        encoding="utf-8",
    )

    selfheal.cmd_selfheal(["echo hello", "--last"])
    out = capsys.readouterr().out
    assert "category: permission" in out
    assert "fix: ai grant /root/secret write" in out


def test_cmd_selfheal_last_with_error_override(tmp_path, capsys, monkeypatch):
    """ai fix --last --error TEXT uses the provided error with the audit log's command."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    audit_log.write_text(
        '{"action": "shell", "detail": "rm /root/secret", "ok": false, "session": "s", '
        '"meta": {"step": 1, "exit": 1, "output": "rm: cannot remove '"'"'/root/secret'"'"': Permission denied"}}\n',
        encoding="utf-8",
    )

    selfheal.cmd_selfheal(["--last", "--error", "custom timeout message"])
    out = capsys.readouterr().out
    assert "category: timeout" in out
    assert "fix: timeout 30 rm /root/secret" in out


def test_cmd_selfheal_last_no_audit_log(capsys, monkeypatch, tmp_path):
    """ai fix --last with no audit log falls back to the provided command with no error."""
    import audit

    monkeypatch.setattr(audit, "AUDIT_FILE", tmp_path / "no-audit.jsonl")
    selfheal.cmd_selfheal(["ls /tmp", "--last"])
    out = capsys.readouterr().out
    assert "category: unknown" in out
    assert "fix: none" in out
