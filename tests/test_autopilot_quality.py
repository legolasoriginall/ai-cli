"""Tests for autonomous completion: verification, loop detection, diagnosis.

The point of these is that `ai auto` must not trust the model. A model that
says TASK_COMPLETE has proved nothing, and a model that repeats a failing
command must be stopped instead of burning the whole step budget.
"""

import json
import time as time_module
from pathlib import Path
from typing import Any

import pytest

import autopilot as ap


def _no_perms(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import audit
    import permissions

    monkeypatch.setattr(permissions, "PERMS_FILE", tmp_path / "missing-perms.json")
    monkeypatch.setattr(audit, "AUDIT_FILE", tmp_path / "audit.jsonl")


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------

def test_completion_requires_a_passing_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASK_COMPLETE is rejected while the verification command fails."""
    _no_perms(monkeypatch, tmp_path)
    state: dict[str, int] = {"checks": 0, "agent": 0}

    def gen(prompt: str, system: str = "") -> str:
        if system == ap.VERIFY_SYSTEM:
            state["checks"] += 1
            # First check fails, second passes.
            return "```bash\ntest -f /nonexistent-marker\n```" if state["checks"] == 1 else "```bash\ntrue\n```"
        state["agent"] += 1
        if state["agent"] == 1:
            return "```bash\necho work\n```"
        return "TASK_COMPLETE"

    result = ap.run_autopilot(
        "do work", gen, max_steps=6, checkpoint_file=tmp_path / "cp.json"
    )
    assert result.done is True
    assert result.verified is True
    assert state["checks"] >= 2, "a failed check must be followed by another attempt"
    assert any("rejected" in s.output or s.ok is False for s in result.steps)


def test_completion_rejected_when_check_never_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)

    def gen(prompt: str, system: str = "") -> str:
        if system == ap.VERIFY_SYSTEM:
            return "```bash\nfalse\n```"
        return "```bash\necho work\n```" if len(prompt) < 400 else "TASK_COMPLETE"

    result = ap.run_autopilot("never done", gen, max_steps=4, checkpoint_file=tmp_path / "cp.json")
    assert result.done is False
    assert result.verified is False


def test_premature_task_complete_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A model claiming success on step 1 did nothing; do not accept it."""
    _no_perms(monkeypatch, tmp_path)
    calls: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return "TASK_COMPLETE"
        return "```bash\necho REAL_WORK\n```"

    result = ap.run_autopilot("work", gen, max_steps=3, checkpoint_file=tmp_path / "cp.json", verify=False)
    assert result.done is False
    assert any("premature" in s.error or "before running" in s.error for s in result.steps)
    assert any("REAL_WORK" in s.output for s in result.steps)


def test_verify_false_accepts_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)

    calls: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        calls["n"] += 1
        return "```bash\ntrue\n```" if calls["n"] == 1 else "TASK_COMPLETE"

    result = ap.run_autopilot("x", gen, max_steps=4, checkpoint_file=tmp_path / "cp.json", verify=False)
    assert result.done is True
    assert result.verified is False


def test_verifier_can_answer_not_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)
    replies: dict[str, int] = {"verify": 0, "agent": 0}

    def gen(prompt: str, system: str = "") -> str:
        if system == ap.VERIFY_SYSTEM:
            replies["verify"] += 1
            return "NOT_DONE the service is still stopped"
        replies["agent"] += 1
        return "```bash\ntrue\n```" if replies["agent"] == 1 else "TASK_COMPLETE"

    result = ap.run_autopilot("start svc", gen, max_steps=3, checkpoint_file=tmp_path / "cp.json")
    assert result.done is False
    assert any("still stopped" in s.output for s in result.steps)


def test_verification_skips_destructive_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)

    calls: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        if system == ap.VERIFY_SYSTEM:
            return "```bash\nrm -rf /\n```"
        calls["n"] += 1
        return "```bash\necho ok\n```" if calls["n"] == 1 else "TASK_COMPLETE"

    result = ap.run_autopilot("x", gen, max_steps=3, checkpoint_file=tmp_path / "cp.json")
    assert "destructive" in result.verify_detail or "skipped" in result.verify_detail


# --------------------------------------------------------------------------
# Loops and diagnosis
# --------------------------------------------------------------------------

def test_repeated_failing_command_is_not_retried_forever(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)

    def gen(prompt: str, system: str = "") -> str:
        return "```bash\nfalse_command_xyz\n```"

    result = ap.run_autopilot("loop", gen, max_steps=8, checkpoint_file=tmp_path / "cp.json", verify=False)
    skipped = [s for s in result.steps if "skipped" in (s.output or "")]
    assert skipped, "a repeated failing command must be skipped"
    # The command actually ran at most 3 times; later attempts were skipped.
    executed = [
        s for s in result.steps
        if s.command == "false_command_xyz" and "skipped" not in (s.output or "")
    ]
    assert len(executed) <= 3


def test_consecutive_failures_stop_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)
    counter: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        counter["n"] += 1
        return f"```bash\nfalse_command_{counter['n']}\n```"

    result = ap.run_autopilot("always fails", gen, max_steps=20, checkpoint_file=tmp_path / "cp.json", verify=False)
    assert result.done is False
    assert "failed in a row" in result.stopped_reason


def test_diagnose_missing_tool() -> None:
    hint = ap.diagnose_failure("frobnicate -x", "/bin/sh: 1: frobnicate: not found")
    assert "not available" in hint


def test_diagnose_permission() -> None:
    hint = ap.diagnose_failure("cat /etc/shadow", "cat: /etc/shadow: Permission denied")
    assert "Permission denied" in hint


def test_diagnose_no_such_file() -> None:
    hint = ap.diagnose_failure("cat /nope", "cat: /nope: No such file or directory")
    assert "does not exist" in hint


def test_diagnose_generic_fallback() -> None:
    hint = ap.diagnose_failure("false", "boom")
    assert "failed" in hint.lower()


def test_is_loop_requires_failures() -> None:
    steps = [ap.Step(1, command="ls", ok=True), ap.Step(2, command="ls", ok=True), ap.Step(3, command="ls", ok=True)]
    assert ap.is_loop(steps, "ls") is False


def test_is_loop_detects_repeat() -> None:
    steps = [ap.Step(i, command="false", ok=False) for i in range(1, 4)]
    assert ap.is_loop(steps, "false") is True


def test_consecutive_failures_counts() -> None:
    steps = [ap.Step(1, command="a", ok=True), ap.Step(2, command="b", ok=False), ap.Step(3, command="c", ok=False)]
    assert ap.consecutive_failures(steps) == 2


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------

def test_summary_reports_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)

    calls: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        if system == ap.VERIFY_SYSTEM:
            return "```bash\ntrue\n```"
        calls["n"] += 1
        return "```bash\necho done\n```" if calls["n"] == 1 else "TASK_COMPLETE"

    result = ap.run_autopilot("x", gen, max_steps=4, checkpoint_file=tmp_path / "cp.json")
    assert result.done
    assert "verified" in result.summary
    assert "Steps executed" in result.summary


def test_summary_reports_stop_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)

    def gen(prompt: str, system: str = "") -> str:
        return "```bash\nfalse\n```"

    result = ap.run_autopilot("x", gen, max_steps=3, checkpoint_file=tmp_path / "cp.json", verify=False)
    assert "MAX STEPS REACHED" in result.summary
    assert "Steps executed" in result.summary


def test_summary_says_nothing_ran_when_model_only_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)

    def gen(prompt: str, system: str = "") -> str:
        return "TASK_COMPLETE"

    result = ap.run_autopilot("x", gen, max_steps=2, checkpoint_file=tmp_path / "cp.json")
    assert result.done is False
    assert "never ran a command" in result.summary
    # Each rejection explains itself instead of looking like a bare command.
    assert "rejected" in result.summary


def test_max_time_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_perms(monkeypatch, tmp_path)
    ticks: dict[str, int] = {"n": 0}

    def fake_clock() -> float:
        ticks["n"] += 1
        return ticks["n"] * 100.0

    monkeypatch.setattr(time_module, "monotonic", fake_clock)

    def gen(prompt: str, system: str = "") -> str:
        return "```bash\necho tick\n```"

    result = ap.run_autopilot(
        "slow", gen, max_steps=20, checkpoint_file=tmp_path / "cp.json", verify=False, max_time=150
    )
    assert "time budget" in result.stopped_reason


# --------------------------------------------------------------------------
# The shared safety gate

def _perms_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, data: dict[str, Any]
) -> None:
    import permissions

    path = tmp_path / "perms.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(permissions, "PERMS_FILE", path)


def test_evaluate_allows_a_harmless_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _perms_file(monkeypatch, tmp_path, {"read": [], "write": [], "system": False})
    decision = ap.evaluate("ls -la")
    assert decision.allowed
    assert decision.reason == ""


def test_evaluate_blocks_a_dangerous_command_without_confirmation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _no_perms(monkeypatch, tmp_path)

    def confirmer(command: str, reason: str) -> bool:
        return False

    decision = ap.evaluate("rm -rf /", assume_yes=False, confirmer=confirmer)
    assert not decision.allowed
    assert "dangerous" in decision.reason
    assert decision.danger


def test_evaluate_allows_a_dangerous_command_when_confirmed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _no_perms(monkeypatch, tmp_path)
    # mkfs is unambiguously destructive; `rm -rf /tmp/x` deliberately is not,
    # because cleaning a temp directory is a normal thing to do.
    decision = ap.evaluate("mkfs.ext4 /dev/sda1", assume_yes=True)
    assert decision.allowed
    assert decision.danger, "the reason must still be reported for the audit log"


def test_evaluate_blocks_an_empty_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _no_perms(monkeypatch, tmp_path)
    for command in ("", "   ", "\n\t"):
        assert not ap.evaluate(command).allowed


def test_evaluate_checks_permissions_before_the_danger_prompt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A forbidden path must never reach the confirmation prompt.

    Asking the user to approve something they already denied is both confusing
    and a way to launder a blocked command past them.
    """
    _perms_file(monkeypatch, tmp_path, {"read": [str(tmp_path)], "write": [], "system": False})

    asked: list[tuple[str, ...]] = []

    def confirmer(*args: str) -> bool:
        asked.append(args)
        return True

    decision = ap.evaluate(
        "rm -rf /etc/passwd", assume_yes=False, confirmer=confirmer
    )
    assert not decision.allowed
    assert "path access not granted" in decision.reason
    assert asked == [], "the dangerous-command prompt ran before the permission check"


def test_evaluate_and_the_guard_subcommand_agree(tmp_path: Path) -> None:
    """`ai_helper.py guard` must be a thin wrapper over evaluate().

    The two used to be hand-written copies. If they drift, `ai agent` and
    `ai auto` can disagree about whether the same command is allowed.
    """
    import inspect

    import ai_helper

    source = inspect.getsource(ai_helper)
    assert "from autopilot import evaluate" in source
    # The old copy-pasted sequence must not come back.
    assert "dangerous command not confirmed" not in source
    assert "path access not granted" not in source
