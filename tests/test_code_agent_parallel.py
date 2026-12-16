"""Parallel execution of consecutive read-only tool calls in code_agent.

Semantics under test: execution/order of hooks, output lines, emit events
and model-context results must stay identical to sequential execution, while
the reads themselves genuinely overlap.
"""

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import code_agent


def make_state(tmp_path: Path, **kw: Any) -> code_agent.State:
    return code_agent.State(
        model="opencode/big-pickle", provider="opencode", cwd=tmp_path, **kw
    )


def _generate(
    first_reply: str, prompts: list[str] | None = None
) -> Callable[[dict[str, Any]], str]:
    calls: dict[str, int] = {"n": 0}

    def generate(payload: dict[str, Any]) -> str:
        calls["n"] += 1
        if prompts is not None:
            prompts.append(payload["prompt"])
        return first_reply if calls["n"] == 1 else "done, Remaining: none"

    return generate


def _line_index(lines: list[str], needle: str) -> int:
    return next(i for i, line in enumerate(lines) if needle in line)


def _tracking_execute(
    real: Callable[[code_agent.State, code_agent.ToolCall], str],
    tracker: dict[str, int],
    lock: threading.Lock,
    executed: list[str] | None = None,
) -> Callable[[code_agent.State, code_agent.ToolCall], str]:
    def tracking(state: code_agent.State, call: code_agent.ToolCall) -> str:
        with lock:
            tracker["active"] += 1
            tracker["max"] = max(tracker["max"], tracker["active"])
            if executed is not None:
                executed.append(call.body)
        try:
            time.sleep(0.1)
            return real(state, call)
        finally:
            with lock:
                tracker["active"] -= 1

    return tracking


def _tool_events(
    events: list[tuple[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    return [data for kind, data in events if kind == "tool"]


def test_parallel_reads_preserve_output_and_context_order(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / "b.txt").write_text("beta", encoding="utf-8")
    (tmp_path / "c.txt").write_text("gamma", encoding="utf-8")
    reply = (
        "```read\na.txt\n```\n```read\nb.txt\n```\n"
        "```bash\necho hi\n```\n```read\nc.txt\n```"
    )
    prompts: list[str] = []
    lines: list[str] = []
    events: list[tuple[str, dict[str, Any]]] = []

    def emit(kind: str, **data: Any) -> None:
        events.append((kind, data))

    code_agent.run_turn(
        make_state(tmp_path, yes=True), _generate(reply, prompts),
        "inspect", lines.append, 5, emit,
    )
    # show_call lines in original order, each result paired before the next call.
    call_a, call_b = _line_index(lines, "a.txt"), _line_index(lines, "b.txt")
    call_bash, call_c = _line_index(lines, "echo hi"), _line_index(lines, "c.txt")
    assert call_a < call_b < call_bash < call_c
    assert call_a < _line_index(lines, "alpha") < call_b
    assert call_b < _line_index(lines, "beta") < call_bash
    bash_out = next(i for i, line in enumerate(lines) if line.strip() == "hi")
    assert call_bash < bash_out < call_c
    assert call_c < _line_index(lines, "gamma")
    assert _line_index(lines, "gamma") < _line_index(lines, "done, Remaining: none")
    # Results fed back to the model in the same order.
    assert len(prompts) == 2
    ctx = prompts[1]
    positions = [ctx.find(s) for s in ("alpha", "beta", "[bash result]", "gamma")]
    assert all(p >= 0 for p in positions) and positions == sorted(positions)
    # emit("tool", ...) events in original order.
    tools = _tool_events(events)
    assert [t["tool"] for t in tools] == ["read", "read", "bash", "read"]
    assert [t["target"] for t in tools] == ["a.txt", "b.txt", "echo hi", "c.txt"]


def test_readonly_run_runs_concurrently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    tracker: dict[str, int] = {"active": 0, "max": 0}
    lock = threading.Lock()
    monkeypatch.setattr(
        code_agent, "execute", _tracking_execute(code_agent.execute, tracker, lock)
    )
    reply = "```read\na.txt\n```\n```read\nb.txt\n```\n```read\nc.txt\n```"

    def sink(line: str) -> None:
        return None

    code_agent.run_turn(
        make_state(tmp_path, yes=True), _generate(reply), "inspect", sink, 5
    )
    assert tracker["max"] >= 2


def test_mutating_call_breaks_parallel_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    tracker: dict[str, int] = {"active": 0, "max": 0}
    lock = threading.Lock()
    monkeypatch.setattr(
        code_agent, "execute", _tracking_execute(code_agent.execute, tracker, lock)
    )
    reply = "```bash\necho hi\n```\n```read\na.txt\n```"

    def sink(line: str) -> None:
        return None

    code_agent.run_turn(
        make_state(tmp_path, yes=True), _generate(reply), "inspect", sink, 5
    )
    assert tracker["max"] == 1


def test_pre_tool_block_inside_parallel_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / "b.txt").write_text("beta", encoding="utf-8")
    (tmp_path / "c.txt").write_text("gamma", encoding="utf-8")
    hook_calls: list[tuple[str, str]] = []
    executed: list[str] = []

    def spy_hook(
        state: code_agent.State,
        name: str,
        emit: Callable[..., None] | None,
        context: str = "",
    ) -> bool:
        hook_calls.append((name, context))
        return name == "pre_tool" and context == "b.txt"

    tracker: dict[str, int] = {"active": 0, "max": 0}
    lock = threading.Lock()
    monkeypatch.setattr(code_agent, "fire_hook", spy_hook)
    monkeypatch.setattr(
        code_agent, "execute",
        _tracking_execute(code_agent.execute, tracker, lock, executed),
    )
    state = make_state(
        tmp_path, yes=True, hooks={"pre_tool": "gate", "post_tool": "notify"}
    )
    prompts: list[str] = []
    lines: list[str] = []
    events: list[tuple[str, dict[str, Any]]] = []

    def emit(kind: str, **data: Any) -> None:
        events.append((kind, data))

    reply = "```read\na.txt\n```\n```read\nb.txt\n```\n```read\nc.txt\n```"
    code_agent.run_turn(state, _generate(reply, prompts), "inspect", lines.append, 5, emit)
    # Blocked call never executed; the other two did (completion order may race).
    assert sorted(executed) == ["a.txt", "c.txt"]
    # pre hooks sequential in original order; post_tool never fired for blocked.
    pre = [ctx for name, ctx in hook_calls if name == "pre_tool"]
    post = [ctx for name, ctx in hook_calls if name == "post_tool"]
    assert pre == ["a.txt", "b.txt", "c.txt"]
    assert len(post) == 2 and not any("blocked by pre_tool hook" in ctx for ctx in post)
    assert "alpha" in post[0] and "gamma" in post[1]
    # Blocked result sits in its original position everywhere.
    ctx = prompts[1]
    assert ctx.find("alpha") < ctx.find("blocked by pre_tool hook") < ctx.find("gamma")
    assert _line_index(lines, "a.txt") < _line_index(lines, "alpha")
    assert _line_index(lines, "alpha") < _line_index(lines, "b.txt")
    assert _line_index(lines, "b.txt") < _line_index(lines, "blocked by pre_tool hook")
    assert _line_index(lines, "blocked by pre_tool hook") < _line_index(lines, "c.txt")
    assert _line_index(lines, "c.txt") < _line_index(lines, "gamma")
    results = [t["result"] for t in _tool_events(events)]
    assert "alpha" in results[0] and results[1] == "blocked by pre_tool hook"
    assert "gamma" in results[2]
