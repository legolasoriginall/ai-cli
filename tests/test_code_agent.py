"""Tests for the Claude Code-style coding agent (`ai code`).

No network and no real model: the generate callable is injected, and shell /
file tools run against a temporary project directory.
"""

import io

import pytest

import code_agent
from autopilot import Decision


def make_state(tmp_path, **kw):
    return code_agent.State(model="opencode/big-pickle", provider="opencode", cwd=tmp_path, **kw)


def test_parse_tool_calls_separates_prose_and_blocks():
    text = (
        "I'll look first.\n"
        "```read\nmain.py\n```\n"
        "```bash\npython3 -m pytest -q\n```\n"
        "done."
    )
    prose, calls = code_agent.parse_tool_calls(text)
    assert "look first" in prose and "done" in prose
    assert [c.kind for c in calls] == ["read", "bash"]
    assert calls[0].body == "main.py"
    assert calls[1].body == "python3 -m pytest -q"


def test_parse_tool_calls_ignores_unknown_fences():
    prose, calls = code_agent.parse_tool_calls("```python\nprint(1)\n```\nhi")
    assert calls == []
    assert "print(1)" in prose


def test_read_lists_numbered_lines(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    state = make_state(tmp_path)
    out = code_agent.tool_read(state, "a.txt")
    assert "   1 one" in out and "   2 two" in out


def test_read_rejects_escape_without_grant(tmp_path):
    secret = tmp_path.parent / "outside.txt"
    secret.write_text("nope", encoding="utf-8")
    state = make_state(tmp_path)
    with pytest.raises(ValueError, match="outside project"):
        code_agent.tool_read(state, str(secret))


def test_list_shows_directory(tmp_path):
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "f.py").write_text("x", encoding="utf-8")
    out = code_agent.tool_list(make_state(tmp_path), "dir")
    assert "d  dir" not in out  # relative to dir itself
    assert "f  f.py" in out


def test_write_creates_backup_of_existing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(code_agent.recover, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("AI_BACKUP_DIR", str(tmp_path / "backups"))
    target = tmp_path / "note.txt"
    target.write_text("old", encoding="utf-8")
    state = make_state(tmp_path)
    msg = code_agent.tool_write(state, "note.txt\n---\nnew")
    assert target.read_text(encoding="utf-8") == "new"
    assert "backup saved" in msg


def test_edit_replaces_once_and_preserves_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(code_agent.recover, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("AI_BACKUP_DIR", str(tmp_path / "backups"))
    target = tmp_path / "note.txt"
    target.write_text("a X b X c", encoding="utf-8")
    state = make_state(tmp_path)
    code_agent.tool_edit(state, "note.txt\n---\nX\n---\nY")
    assert target.read_text(encoding="utf-8") == "a Y b X c"


def test_edit_missing_text_raises(tmp_path):
    target = tmp_path / "note.txt"
    target.write_text("abc", encoding="utf-8")
    with pytest.raises(ValueError, match="not found"):
        code_agent.tool_edit(make_state(tmp_path), "note.txt\n---\nZZZ\n---\nY")


def test_bash_blocked_command_is_not_executed(tmp_path, monkeypatch):
    monkeypatch.setattr(code_agent, "evaluate", lambda cmd, assume_yes: Decision(False, "blocked: test"))
    monkeypatch.setattr(code_agent, "run_command", lambda cmd: pytest.fail("should not run"))
    out = code_agent.tool_bash(make_state(tmp_path), "rm -rf /")
    assert out.startswith("blocked:")


def test_run_turn_feeds_tool_result_back_to_model(tmp_path):
    prompts = []

    def generate(payload):
        prompts.append(payload["prompt"])
        if len(prompts) == 1:
            return "```read\nmain.py\n```"
        return "I read the file; done."

    (tmp_path / "main.py").write_text("print('hi')", encoding="utf-8")
    state = make_state(tmp_path)
    buf = io.StringIO()
    code_agent.run_turn(state, generate, "explain main.py", lambda s: buf.write(s + "\n"), 5)
    assert len(prompts) == 2
    assert "[read result]" in prompts[1]
    assert "print('hi')" in prompts[1]
    assert "I read the file" in buf.getvalue()


def test_run_turn_stops_at_iteration_cap(tmp_path, monkeypatch):
    calls = {"n": 0}

    def generate(payload):
        calls["n"] += 1
        return "```bash\necho hi\n```"

    monkeypatch.setattr(code_agent, "evaluate", lambda cmd, assume_yes: Decision(False, "blocked"))
    state = make_state(tmp_path)
    buf = io.StringIO()
    code_agent.run_turn(state, generate, "loop", lambda s: buf.write(s + "\n"), 3)
    assert calls["n"] == 3


def test_slash_commands(tmp_path):
    state = make_state(tmp_path)
    buf = []
    assert code_agent.apply_slash("/model opencode/x", state, buf.append) == "ok"
    assert state.model == "opencode/x"
    assert code_agent.apply_slash("/provider blockrun", state, buf.append) == "ok"
    assert state.provider == "blockrun"
    assert code_agent.apply_slash("/yes", state, buf.append) == "ok"
    assert state.yes is True
    assert code_agent.apply_slash("/exit", state, buf.append) == "exit"


def test_run_code_agent_one_shot(tmp_path):
    def generate(payload):
        return "hello from the model"

    state = make_state(tmp_path)
    buf = io.StringIO()
    code_agent.run_code_agent(
        generate, task="say hi", model=state.model, provider=state.provider,
        output=lambda s: buf.write(s + "\n"),
    )
    assert "hello from the model" in buf.getvalue()


def test_interactive_repl_reads_edits_and_saves(tmp_path, monkeypatch):
    """Full REPL: read -> edit -> final answer -> /exit saves a session."""
    monkeypatch.setattr(code_agent.recover, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("AI_BACKUP_DIR", str(tmp_path / "backups"))
    saved = {}
    monkeypatch.setattr(code_agent, "save_session", lambda name, hist, meta: (saved.update(name=name, hist=hist), "session.json")[1])
    (tmp_path / "app.py").write_text("print('old')", encoding="utf-8")

    step = {"n": 0}

    def generate(payload):
        step["n"] += 1
        if step["n"] == 1:
            return "look\n```read\napp.py\n```"
        if step["n"] == 2:
            return "edit\n```edit\napp.py\n---\nold\n---\nnew\n```"
        return "done: app.py now prints 'new'."

    lines = iter(["fix app.py", "/exit"])
    buf = io.StringIO()
    code_agent.run_code_agent(
        generate,
        model="opencode/big-pickle",
        provider="opencode",
        interactive=True,
        cwd=tmp_path,
        input_fn=lambda prompt: next(lines),
        output=lambda s: buf.write(str(s) + "\n"),
    )
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "print('new')"
    text = buf.getvalue()
    assert "Read(app.py)" in text and "Edit(app.py)" in text
    assert "done: app.py" in text
    assert saved["name"] == "code"


def test_workflow_prompt_asks_for_verification_and_report():
    assert "verify" in code_agent.CODE_SYSTEM.lower()
    assert "Changed:" in code_agent.CODE_SYSTEM
    assert "Verified:" in code_agent.CODE_SYSTEM
    assert "Remaining:" in code_agent.CODE_SYSTEM


def test_compact_history_keeps_tail():
    text = "".join(f"line {i}\n" for i in range(1000))
    compacted = code_agent.compact_history(text, keep=50)
    assert "compacted" in compacted
    assert len(compacted) < len(text)
    assert "line 999" in compacted
    assert code_agent.compact_history("short", keep=50) == "short"


def test_slash_compact_announces_and_shrinks(tmp_path):
    state = make_state(tmp_path)
    state.history = "x" * 5000
    messages = []
    code_agent.apply_slash("/compact", state, messages.append)
    assert len(state.history) < 5000
    assert any("Compacted history" in m for m in messages)


def test_slash_diff_reports_non_git_dir(tmp_path, monkeypatch):
    state = make_state(tmp_path)
    monkeypatch.setattr(code_agent, "run_command", lambda cmd: ("not a git repo", 128))
    messages = []
    code_agent.apply_slash("/diff", state, messages.append)
    assert any("Not a git repository" in m for m in messages)


def test_resume_loads_saved_session(tmp_path, monkeypatch):
    monkeypatch.setattr(
        code_agent, "load_session",
        lambda name: {"history": "User: old\n", "metadata": {"model": "opencode/old"}},
    )
    buf = io.StringIO()
    code_agent.run_code_agent(
        lambda p: "final answer",
        model="opencode/new", provider="opencode", resume="my-session",
        task="continue", output=lambda s: buf.write(str(s) + "\n"),
    )
    assert "final answer" in buf.getvalue()
