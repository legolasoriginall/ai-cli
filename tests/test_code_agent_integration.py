"""Integration tests for ai code REPL.

These tests verify the coding agent works end-to-end without a model,
using mocked generation.
"""

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402


def _read_write_mock() -> Callable[[dict[str, Any]], str]:
    calls: dict[str, int] = {"n": 0}

    def mock_generate(payload: dict[str, Any]) -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return "```read\ntest.py\n```"
        if calls["n"] == 2:
            return ("```edit\ntest.py\n---\ndef hello():\n    print('world')\n"
                    "---\ndef hello():\n    print('universe')\n```")
        return "Task complete. TASK_COMPLETE"

    return mock_generate


def test_code_agent_read_write_cycle(tmp_path: Path) -> None:
    """Test read -> edit -> write cycle."""
    from code_agent import run_code_agent

    test_file = tmp_path / "test.py"
    test_file.write_text("def hello():\n    print('world')\n")

    mock_generate = _read_write_mock()

    exit_code = run_code_agent(
        mock_generate,
        task="Change 'world' to 'universe' in test.py and run it",
        model="test",
        provider="test",
        yes=True,
        max_iter=5,
        cwd=tmp_path,
        output=lambda x: None,
    )

    content = test_file.read_text()
    assert "universe" in content
    assert "world" not in content
    assert exit_code == 0


def test_code_agent_grep_tool(tmp_path: Path) -> None:
    """Test grep tool finds patterns."""
    from code_agent import run_code_agent

    # Create test files
    (tmp_path / "a.py").write_text("import os\nimport sys\n")
    (tmp_path / "b.py").write_text("import json\nimport os\n")
    (tmp_path / "c.txt").write_text("no imports here\n")

    call_log: list[str] = []
    _calls: dict[str, int] = {"n": 0}

    def mock_generate(payload: dict[str, Any]) -> str:
        call_log.append(payload.get("prompt", ""))
        _calls["n"] += 1
        if _calls["n"] == 1:
            return '''```grep
import
```'''
        return "TASK_COMPLETE"

    exit_code = run_code_agent(
        mock_generate,
        task="Find all files with 'import' in them",
        model="test",
        provider="test",
        yes=True,
        max_iter=3,
        cwd=tmp_path,
        output=lambda x: None,
    )

    # The grep result must be fed back into the next prompt. (Full prompt,
    # not a prefix slice: long tmp paths on macOS push the tool section
    # beyond the first 100 chars.)
    assert any("a.py:1" in c for c in call_log)
    assert exit_code == 0


def test_code_agent_list_tool(tmp_path: Path) -> None:
    """Test list tool shows directory contents."""
    from code_agent import run_code_agent

    (tmp_path / "file1.py").write_text("# file1\n")
    (tmp_path / "file2.py").write_text("# file2\n")
    (tmp_path / "subdir").mkdir()
    (tmp_path / "subdir" / "file3.py").write_text("# file3\n")

    def mock_generate(payload: dict[str, Any]) -> str:
        prompt = payload.get("prompt", "")
        if "list" in prompt.lower() and "." in prompt:
            return '''```list
.
```'''
        return "TASK_COMPLETE"

    exit_code = run_code_agent(
        mock_generate,
        task="List files in current directory",
        model="test",
        provider="test",
        yes=True,
        max_iter=3,
        cwd=tmp_path,
        output=lambda x: None,
    )

    assert exit_code == 0


def test_code_agent_batch_tool(tmp_path: Path) -> None:
    """Test batch tool runs multiple commands."""
    from code_agent import run_code_agent

    (tmp_path / "file1.txt").write_text("a\n")
    (tmp_path / "file2.txt").write_text("b\n")

    def mock_generate(payload: dict[str, Any]) -> str:
        prompt = payload.get("prompt", "")
        if "batch" in prompt.lower():
            return '''```batch
echo "first"
echo "second"
```'''
        return "TASK_COMPLETE"

    exit_code = run_code_agent(
        mock_generate,
        task="Run two echo commands in batch",
        model="test",
        provider="test",
        yes=True,
        max_iter=3,
        cwd=tmp_path,
        output=lambda x: None,
    )

    assert exit_code == 0


def test_code_agent_permission_gate(tmp_path: Path) -> None:
    """Test permission gate blocks outside access."""
    from code_agent import State, resolve_path

    state = State(model="test", provider="test", cwd=tmp_path, yes=True)

    # Should fail - outside project
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("secret")

    try:
        resolve_path(state, str(outside), "read")
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "outside project" in str(e)
        assert "ai grant" in str(e)


def test_code_agent_session_persist(tmp_path: Path) -> None:
    """Test session save/load roundtrip."""
    from code_agent import State, persist, load_resume

    state = State(model="test", provider="test", cwd=tmp_path, yes=True)
    state.history = "User: hello\nAssistant: hi\n"
    state.todo = "- [x] task 1\n- [ ] task 2"
    state.session = "test-session"

    # Persist
    path = persist(state)
    assert path.exists()

    # Load into new state
    new_state = State(model="test", provider="test", cwd=tmp_path, yes=True)
    load_resume(new_state, "test-session", output=lambda x: None)

    assert new_state.history == state.history
    assert new_state.todo == state.todo
    assert new_state.session == state.session


def test_code_agent_compact_history(tmp_path: Path) -> None:
    """Test history compaction keeps tail."""
    from code_agent import compact_history

    long_history = "User: " + "x" * 10000 + "\nAssistant: ok\n" * 100
    compacted = compact_history(long_history, keep=2000)

    assert len(compacted) <= 2500  # roughly keep + overhead
    assert "Assistant: ok" in compacted
    assert "..." in compacted  # ellipsis marker


def test_code_agent_slash_commands(tmp_path: Path) -> None:
    """Test slash command parsing."""
    from code_agent import apply_slash, State

    state = State(model="test", provider="test", cwd=tmp_path, yes=True)

    # /help
    result = apply_slash("/help", state, lambda x: None, None)
    assert result == "ok"

    # /short
    result = apply_slash("/short", state, lambda x: None, None)
    assert result == "ok"
    assert state.short is True

    # /clear
    state.history = "some history"
    state.context = "some context"
    result = apply_slash("/clear", state, lambda x: None, None)
    assert result == "ok"
    assert state.history == ""
    assert state.context == ""

    # /exit
    result = apply_slash("/exit", state, lambda x: None, None)
    assert result == "exit"

    # Unknown command
    result = apply_slash("/unknown", state, lambda x: None, None)
    assert result == "ok"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
