"""Tests for the verification evidence ledger and repeated-failure guard."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import code_agent
import evidence


def make_state(tmp_path: Path, **kw: Any) -> code_agent.State:
    return code_agent.State(
        model="opencode/big-pickle", provider="opencode", cwd=tmp_path, **kw)


# --- check detection -------------------------------------------------------

def test_is_check_recognises_verification_commands() -> None:
    for cmd in ("python3 -m pytest -q", "pytest tests", "ruff check .",
                "npm test", "cargo test", "bash -n ai",
                "python3 scripts/review_gate.py", "go vet ./...", "tsc --noEmit"):
        assert evidence.is_check(cmd), cmd


def test_is_check_ignores_ordinary_commands() -> None:
    for cmd in ("ls -la", "cat README.md", "git status", "echo hi"):
        assert not evidence.is_check(cmd), cmd


# --- ledger ----------------------------------------------------------------

def test_record_and_fresh() -> None:
    ledger = evidence.Ledger()
    ledger.record("pytest -q", ok=True)
    assert len(ledger.fresh()) == 1
    assert ledger.stale() == []


def test_mutation_revokes_prior_evidence() -> None:
    ledger = evidence.Ledger()
    ledger.record("pytest -q", ok=True)
    ledger.touch()
    assert ledger.fresh() == []
    assert len(ledger.stale()) == 1


def test_check_after_mutation_is_fresh_again() -> None:
    ledger = evidence.Ledger()
    ledger.record("pytest -q", ok=True)
    ledger.touch()
    ledger.record("pytest -q", ok=True)
    assert len(ledger.fresh()) == 1 and len(ledger.stale()) == 1


def test_summary_counts_states() -> None:
    ledger = evidence.Ledger()
    ledger.record("pytest", ok=True)
    ledger.record("ruff", ok=False)
    ledger.touch()
    text = ledger.summary()
    assert "0 fresh" in text and "1 stale" in text and "1 failed" in text


def test_summary_when_empty() -> None:
    assert "No verification" in evidence.Ledger().summary()


def test_context_block_empty_without_entries() -> None:
    assert evidence.Ledger().context_block() == ""


def test_context_block_marks_stale_and_warns() -> None:
    ledger = evidence.Ledger()
    ledger.record("pytest -q", ok=True)
    ledger.touch()
    block = ledger.context_block()
    assert "[STALE] pytest -q" in block
    assert "rerun before claiming" in block


def test_context_block_marks_failed() -> None:
    ledger = evidence.Ledger()
    ledger.record("ruff check .", ok=False)
    assert "[FAILED] ruff check ." in ledger.context_block()


# --- failure guard ---------------------------------------------------------

def test_failure_guard_trips_at_limit() -> None:
    guard = evidence.FailureGuard(limit=3)
    assert not guard.observe("pytest -q", ok=False)
    assert not guard.observe("pytest -q", ok=False)
    assert guard.observe("pytest -q", ok=False)
    assert guard.tripped == "pytest -q"


def test_failure_guard_resets_on_success() -> None:
    guard = evidence.FailureGuard(limit=2)
    assert not guard.observe("make", ok=False)
    assert not guard.observe("make", ok=True)
    assert not guard.observe("make", ok=False)
    assert guard.tripped == ""


def test_failure_guard_separates_distinct_commands() -> None:
    guard = evidence.FailureGuard(limit=2)
    guard.observe("pytest", ok=False)
    assert not guard.observe("ruff", ok=False)
    assert guard.tripped == ""


def test_fingerprint_is_stable_and_short() -> None:
    assert evidence.fingerprint("x") == evidence.fingerprint(" x ")
    assert len(evidence.fingerprint("x")) == 16


# --- agent integration -----------------------------------------------------

def test_bash_check_is_recorded_in_ledger(tmp_path: Path, monkeypatch: Any) -> None:
    # Stub the shell runner: really executing `pytest -q` here re-runs the
    # whole suite inside the test (the bash tool runs in the process cwd),
    # which recurses in editable installs and blows the per-test timeout.
    monkeypatch.setattr(
        code_agent, "run_command", lambda command, **kw: ("1 passed", 0))
    state = make_state(tmp_path)
    code_agent.run_turn(state, lambda p: "```bash\npytest -q\n```", "t",
                        lambda s: None, 1)
    assert state.ledger is not None
    assert any("pytest" in e.command for e in state.ledger.entries)


def test_write_tool_marks_evidence_stale(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.ledger = evidence.Ledger()
    state.ledger.record("pytest -q", ok=True)
    code_agent.track_outcome(state, code_agent.ToolCall("write", "a.py\n---\nx"), "Wrote a.py")
    assert state.ledger.stale()


def test_failed_tool_does_not_touch_ledger(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.ledger = evidence.Ledger()
    code_agent.track_outcome(state, code_agent.ToolCall("write", "a.py"), "error: denied")
    assert not state.ledger.stale()


def test_non_bash_failure_counts_towards_guard(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.guard = evidence.FailureGuard(limit=2)
    call = code_agent.ToolCall("read", "missing.py")
    code_agent.track_outcome(state, call, "error: no such file")
    assert state.guard is not None
    assert not state.guard.tripped
    code_agent.track_outcome(state, call, "error: no such file")
    assert state.guard.tripped


def test_run_turn_stops_after_repeated_failure(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    outputs: list[str] = []
    reply = "```bash\nmake explode\n```"

    def execute(state: code_agent.State, call: code_agent.ToolCall) -> str:
        return "error: boom"

    orig = code_agent.execute
    code_agent.execute = execute
    try:
        code_agent.run_turn(state, lambda p: reply, "t",
                            lambda s: outputs.append(s), 12)
    finally:
        code_agent.execute = orig
    assert "Stopping: the same command failed" in "\n".join(outputs)


def test_ledger_block_is_injected_into_context(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.ledger = evidence.Ledger()
    state.ledger.record("pytest -q", ok=True)
    assert "[ok] pytest -q" in code_agent.build_context(state, "goal")


def test_slash_evidence_reports_state(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.ledger = evidence.Ledger()
    state.ledger.record("pytest -q", ok=True)
    buf = io.StringIO()

    def write_line(s: str) -> None:
        buf.write(s + "\n")

    assert code_agent.slash_extras("/evidence", "", state, write_line)
    text = buf.getvalue()
    assert "Evidence:" in text and "[ok] pytest -q" in text


def test_slash_evidence_without_ledger(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    buf = io.StringIO()

    def write_line(s: str) -> None:
        buf.write(s + "\n")

    assert code_agent.slash_extras("/evidence", "", state, write_line)
    assert "No verification" in buf.getvalue()


# --- regression: shell exit codes must drive success/failure ---------------

def test_result_ok_reads_shell_exit_code() -> None:
    assert code_agent.result_ok("[exit 0]")
    assert code_agent.result_ok("1 passed\n[exit 0]")
    assert not code_agent.result_ok("[exit 1]")
    assert not code_agent.result_ok("boom\n[exit 2]")
    assert not code_agent.result_ok("error: nope")
    assert not code_agent.result_ok("blocked: needs grant")
    assert code_agent.result_ok("")


def test_failing_check_is_not_recorded_as_fresh_evidence() -> None:
    ledger = evidence.Ledger()
    ledger.record("pytest -q", ok=code_agent.result_ok("1 failed\n[exit 1]"))
    assert ledger.fresh() == []
    assert len(ledger.failed()) == 1


def test_failing_bash_counts_towards_failure_guard(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.guard = evidence.FailureGuard(limit=2)
    call = code_agent.ToolCall("bash", "make build")
    code_agent.track_outcome(state, call, "boom\n[exit 2]")
    assert state.guard is not None
    assert not state.guard.tripped
    code_agent.track_outcome(state, call, "boom\n[exit 2]")
    assert state.guard.tripped


def test_failed_check_stays_failed_after_mutation() -> None:
    ledger = evidence.Ledger()
    ledger.record("ruff check .", ok=False)
    ledger.touch()
    assert "[FAILED] ruff check ." in ledger.context_block()
    assert ledger.fresh() == []


def test_verify_is_an_alias_of_evidence(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.ledger = evidence.Ledger()
    state.ledger.record("pytest -q", ok=False)
    buf = io.StringIO()

    def write_line(s: str) -> None:
        buf.write(s + "\n")

    assert code_agent.slash_extras("/verify", "", state, write_line)
    text = buf.getvalue()
    assert "[FAILED] pytest -q" in text
