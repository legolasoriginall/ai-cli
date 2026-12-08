"""Integration tests for ai code REPL.

These tests verify the coding agent works end-to-end without a model,
using mocked generation.
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


def test_code_agent_read_write_cycle(tmp_path):
    """Test read -> edit -> write cycle."""
    from code_agent import State, run_code_agent

    # Create test file
    test_file = tmp_path / "test.py"
    test_file.write_text("def hello():\n    print('world')\n")

    def mock_generate(payload: dict) -> str:
        prompt = payload.get("prompt", "")
        if "read" in prompt.lower() and "test.py" in prompt:
            return '''```read
test.py
```'''
        elif "edit" in prompt.lower() and "world" in prompt:
            return '''```edit
test.py
---
def hello():
    print('world')
---
def hello():
    print('universe')
```'''
        elif "bash" in prompt.lower() and "pytest" in prompt:
            return '''```bash
python3 test.py
```'''
        return "Task complete. TASK_COMPLETE"

    state = State(
        model="test",
        provider="test",
        cwd=tmp_path,
        yes=True,
    )

    # Run with mocked generate
    exit_code = run_code_agent(
        mock_generate,
        task="Change 'world' to 'universe' in test.py and run it",
        model="test",
        provider="test",
        yes=True,
        max_iter=5,
        output=lambda x: None,
    )

    # Verify file was changed
    content = test_file.read_text()
    assert "universe" in content
    assert "world" not in content
    assert exit_code == 0


def test_code_agent_grep_tool(tmp_path):
    """Test grep tool finds patterns."""
    from code_agent import State, run_code_agent

    # Create test files
    (tmp_path / "a.py").write_text("import os\nimport sys\n")
    (tmp_path / "b.py").write_text("import json\nimport os\n")
    (tmp_path / "c.txt").write_text("no imports here\n")

    call_log = []

    def mock_generate(payload: dict) -> str:
        prompt = payload.get("prompt", "")
        call_log.append(payload.get("prompt", "")[:100])

        if "grep" in prompt.lower() and "import" in prompt:
            return '''```grep
import
```'''
        return "TASK_COMPLETE"

    state = State(model="test", provider="test", cwd=tmp_path, yes=True)

    exit_code = run_code_agent(
        mock_generate,
        task="Find all files with 'import' in them",
        model="test",
        provider="test",
        yes=True,
        max_iter=3,
        output=lambda x: None,
    )

    # Check grep was called
    grep_calls = [c for c in call_log if "grep" in c.lower()]
    assert len(grep_calls) > 0
    assert exit_code == 0


def test_code_agent_list_tool(tmp_path):
    """Test list tool shows directory contents."""
    from code_agent import State, run_code_agent

    (tmp_path / "file1.py").write_text("# file1\n")
    (tmp_path / "file2.py").write_text("# file2\n")
    (tmp_path / "subdir").mkdir()
    (tmp_path / "subdir" / "file3.py").write_text("# file3\n")

    def mock_generate(payload: dict) -> str:
        prompt = payload.get("prompt", "")
        if "list" in prompt.lower() and "." in prompt:
            return '''```list
.
```'''
        return "TASK_COMPLETE"

    state = State(model="test", provider="test", cwd=tmp_path, yes=True)

    exit_code = run_code_agent(
        mock_generate,
        task="List files in current directory",
        model="test",
        provider="test",
        yes=True,
        max_iter=3,
        output=lambda x: None,
    )

    assert exit_code == 0


def test_code_agent_batch_tool(tmp_path):
    """Test batch tool runs multiple commands."""
    from code_agent import State, run_code_agent

    (tmp_path / "file1.txt").write_text("a\n")
    (tmp_path / "file2.txt").write_text("b\n")

    def mock_generate(payload: dict) -> str:
        prompt = payload.get("prompt", "")
        if "batch" in prompt.lower():
            return '''```batch
echo "first"
echo "second"
```'''
        return "TASK_COMPLETE"

    state = State(model="test", provider="test", cwd=tmp_path, yes=True)

    exit_code = run_code_agent(
        mock_generate,
        task="Run two echo commands in batch",
        model="test",
        provider="test",
        yes=True,
        max_iter=3,
        output=lambda x: None,
    )

    assert exit_code == 0


def test_code_agent_permission_gate(tmp_path):
    """Test permission gate blocks outside access."""
    from code_agent import State, run_code_agent, resolve_path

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


def test_code_agent_session_persist(tmp_path):
    """Test session save/load roundtrip."""
    from code_agent import State, persist, load_resume
    import os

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


def test_code_agent_compact_history(tmp_path):
    """Test history compaction keeps tail."""
    from code_agent import compact_history

    long_history = "User: " + "x" * 10000 + "\nAssistant: ok\n" * 100
    compacted = compact_history(long_history, keep=2000)

    assert len(compacted) <= 2500  # roughly keep + overhead
    assert "Assistant: ok" in compacted
    assert "..." in compacted  # ellipsis marker


def test_code_agent_slash_commands(tmp_path):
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