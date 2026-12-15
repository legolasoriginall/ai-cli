"""Tests for the Claude Code-style coding agent (`ai code`).

No network and no real model: the generate callable is injected, and shell /
file tools run against a temporary project directory.
"""

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

import code_agent
import recover as recover_mod
from autopilot import Decision


def _write(buf: io.StringIO, text: str) -> None:
    buf.write(text)


def make_state(tmp_path: Path, **kw: Any) -> code_agent.State:
    return code_agent.State(model="opencode/big-pickle", provider="opencode", cwd=tmp_path, **kw)


def test_parse_tool_calls_separates_prose_and_blocks() -> None:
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


def test_parse_tool_calls_ignores_unknown_fences() -> None:
    prose, calls = code_agent.parse_tool_calls("```python\nprint(1)\n```\nhi")
    assert calls == []
    assert "print(1)" in prose


def test_read_lists_numbered_lines(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    state = make_state(tmp_path)
    out = code_agent.tool_read(state, "a.txt")
    assert "   1 one" in out and "   2 two" in out


def test_read_rejects_escape_without_grant(tmp_path: Path) -> None:
    secret = tmp_path.parent / "outside.txt"
    secret.write_text("nope", encoding="utf-8")
    state = make_state(tmp_path)
    with pytest.raises(ValueError, match="outside project"):
        code_agent.tool_read(state, str(secret))


def test_list_shows_directory(tmp_path: Path) -> None:
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "f.py").write_text("x", encoding="utf-8")
    out = code_agent.tool_list(make_state(tmp_path), "dir")
    assert "d  dir" not in out  # relative to dir itself
    assert "f  f.py" in out


def test_write_creates_backup_of_existing_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recover_mod, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("AI_BACKUP_DIR", str(tmp_path / "backups"))
    target = tmp_path / "note.txt"
    target.write_text("old", encoding="utf-8")
    state = make_state(tmp_path)
    msg = code_agent.tool_write(state, "note.txt\n---\nnew")
    assert target.read_text(encoding="utf-8") == "new"
    assert "backup saved" in msg


def test_edit_replaces_once_and_preserves_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recover_mod, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("AI_BACKUP_DIR", str(tmp_path / "backups"))
    target = tmp_path / "note.txt"
    target.write_text("a X b X c", encoding="utf-8")
    state = make_state(tmp_path)
    code_agent.tool_edit(state, "note.txt\n---\nX\n---\nY")
    assert target.read_text(encoding="utf-8") == "a Y b X c"


def test_edit_missing_text_raises(tmp_path: Path) -> None:
    target = tmp_path / "note.txt"
    target.write_text("abc", encoding="utf-8")
    with pytest.raises(ValueError, match="not found"):
        code_agent.tool_edit(make_state(tmp_path), "note.txt\n---\nZZZ\n---\nY")


def test_bash_blocked_command_is_not_executed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "evaluate", lambda cmd, assume_yes: Decision(False, "blocked: test"))
    monkeypatch.setattr(code_agent, "run_command", lambda cmd: pytest.fail("should not run"))
    out = code_agent.tool_bash(make_state(tmp_path), "rm -rf /")
    assert out.startswith("blocked:")


def test_bash_tool_runs_in_state_cwd(tmp_path: Path) -> None:
    # The agent's bash tool must run inside the project directory
    # (state.cwd), not wherever the host process happens to be.
    out = code_agent.tool_bash(make_state(tmp_path, yes=True), "pwd")
    first_line = out.splitlines()[0].strip()
    assert Path(first_line).resolve() == tmp_path.resolve()


def test_run_turn_feeds_tool_result_back_to_model(tmp_path: Path) -> None:
    prompts: list[str] = []

    def generate(payload: dict[str, Any]) -> str:
        prompts.append(payload["prompt"])
        if len(prompts) == 1:
            return "```read\nmain.py\n```"
        return "I read the file; done."

    (tmp_path / "main.py").write_text("print('hi')", encoding="utf-8")
    state = make_state(tmp_path)
    buf = io.StringIO()
    code_agent.run_turn(state, generate, "explain main.py", lambda s: _write(buf, s + "\n"), 5)
    assert len(prompts) == 2
    assert "[read result]" in prompts[1]
    assert "print('hi')" in prompts[1]
    assert "I read the file" in buf.getvalue()


def test_run_turn_stops_at_iteration_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def generate(payload: dict[str, Any]) -> str:
        calls["n"] += 1
        return "```bash\necho hi\n```"

    monkeypatch.setattr(code_agent, "evaluate", lambda cmd, assume_yes: Decision(False, "blocked"))
    state = make_state(tmp_path)
    buf = io.StringIO()
    code_agent.run_turn(state, generate, "loop", lambda s: _write(buf, s + "\n"), 3)
    assert calls["n"] == 3


def test_slash_commands(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    buf: list[str] = []
    assert code_agent.apply_slash("/model opencode/x", state, buf.append) == "ok"
    assert state.model == "opencode/x"
    assert code_agent.apply_slash("/provider blockrun", state, buf.append) == "ok"
    assert state.provider == "blockrun"
    assert code_agent.apply_slash("/yes", state, buf.append) == "ok"
    assert state.yes is True
    assert code_agent.apply_slash("/exit", state, buf.append) == "exit"


def test_run_code_agent_one_shot(tmp_path: Path) -> None:
    def generate(payload: dict[str, Any]) -> str:
        return "hello from the model"

    state = make_state(tmp_path)
    buf = io.StringIO()
    code_agent.run_code_agent(
        generate, task="say hi", model=state.model, provider=state.provider,
        output=lambda s: _write(buf, s + "\n"),
    )
    assert "hello from the model" in buf.getvalue()


def test_interactive_repl_reads_edits_and_saves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Full REPL: read -> edit -> final answer -> /exit saves a session."""
    monkeypatch.setattr(recover_mod, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("AI_BACKUP_DIR", str(tmp_path / "backups"))
    saved: dict[str, Any] = {}

    def fake_save(name: str, hist: str, meta: dict[str, Any] | None = None) -> str:
        saved.update(name=name, hist=hist)
        return "session.json"

    monkeypatch.setattr(code_agent, "save_session", fake_save)
    (tmp_path / "app.py").write_text("print('old')", encoding="utf-8")

    step = {"n": 0}

    def generate(payload: dict[str, Any]) -> str:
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
        output=lambda s: _write(buf, str(s) + "\n"),
    )
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "print('new')"
    text = buf.getvalue()
    assert "Read(app.py)" in text and "Edit(app.py)" in text
    assert "done: app.py" in text
    assert saved["name"] == "code"


def test_workflow_prompt_asks_for_verification_and_report() -> None:
    assert "verify" in code_agent.CODE_SYSTEM.lower()
    assert "Changed:" in code_agent.CODE_SYSTEM
    assert "Verified:" in code_agent.CODE_SYSTEM
    assert "Remaining:" in code_agent.CODE_SYSTEM


def test_compact_history_keeps_tail() -> None:
    text = "".join(f"line {i}\n" for i in range(1000))
    compacted = code_agent.compact_history(text, keep=50)
    assert "compacted" in compacted
    assert len(compacted) < len(text)
    assert "line 999" in compacted
    assert code_agent.compact_history("short", keep=50) == "short"


def test_slash_compact_announces_and_shrinks(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    state.history = "x" * 5000
    messages: list[str] = []
    code_agent.apply_slash("/compact", state, messages.append)
    assert len(state.history) < 5000
    assert any("Compacted history" in m for m in messages)


def test_slash_diff_reports_non_git_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = make_state(tmp_path)
    monkeypatch.setattr(code_agent, "run_command", lambda cmd: ("not a git repo", 128))
    messages: list[str] = []
    code_agent.apply_slash("/diff", state, messages.append)
    assert any("Not a git repository" in m for m in messages)


def test_resume_loads_saved_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        code_agent, "load_session",
        lambda name: {"history": "User: old\n", "metadata": {"model": "opencode/old"}},
    )
    buf = io.StringIO()
    code_agent.run_code_agent(
        lambda p: "final answer",
        model="opencode/new", provider="opencode", resume="my-session",
        task="continue", output=lambda s: _write(buf, str(s) + "\n"),
    )
    assert "final answer" in buf.getvalue()


def test_grep_tool_finds_matches_and_skips_caches(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("zero\nneedle here\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("nothing\n", encoding="utf-8")
    hidden = tmp_path / ".git"
    hidden.mkdir()
    (hidden / "config").write_text("needle hidden\n", encoding="utf-8")
    out = code_agent.tool_grep(make_state(tmp_path), "needle")
    assert "a.py:2: needle here" in out
    assert ".git" not in out
    assert "nothing" not in out


def test_grep_tool_rejects_absolute_path_outside_project(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-grep.txt"
    outside.write_text("secret needle\n", encoding="utf-8")
    state = make_state(tmp_path)
    out = code_agent.execute(state, code_agent.ToolCall("grep", f"needle\n---\n{outside}"))
    assert out.startswith("error: outside project")
    outside.unlink()


def test_short_prompt_is_used_when_requested(tmp_path: Path) -> None:
    assert len(code_agent.CODE_SYSTEM_SHORT) < len(code_agent.CODE_SYSTEM)
    assert "```bash" in code_agent.CODE_SYSTEM_SHORT
    assert "```grep" not in code_agent.CODE_SYSTEM_SHORT
    seen: dict[str, Any] = {}

    def generate(payload: dict[str, Any]) -> str:
        seen.update(payload)
        return "done"

    code_agent.run_turn(make_state(tmp_path, short=True), generate, "task", lambda s: None, 2)
    assert seen["system"] == code_agent.CODE_SYSTEM_SHORT
    default = {}
    code_agent.ask(
        make_state(tmp_path),
        lambda payload: default.update(payload) or "x",
        "p", "",
    )
    assert default["system"] == code_agent.CODE_SYSTEM


def test_slash_short_toggles_state(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    messages: list[str] = []
    code_agent.apply_slash("/short", state, messages.append)
    assert state.short is True
    assert any("Compact prompt: on" in m for m in messages)
    code_agent.apply_slash("/short", state, messages.append)
    assert state.short is False


def test_slash_skills_lists_and_loads_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    import skills as skills_mod

    monkeypatch.setattr(
        skills_mod, "catalogue",
        lambda: "Available skills (say LOAD_SKILL <name> to load one):\n- demo: does things",
    )
    monkeypatch.setattr(
        skills_mod, "get",
        lambda name: types.SimpleNamespace(name="demo", body="DO THE THING"),
    )
    state = make_state(tmp_path)
    messages: list[str] = []
    code_agent.apply_slash("/skills", state, messages.append)
    assert any("demo" in m for m in messages)
    code_agent.apply_slash("/skills demo", state, messages.append)
    assert "DO THE THING" in state.context


def test_slash_memory_adds_and_recalls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import memory as memory_mod

    monkeypatch.setattr(memory_mod, "MEMORY_FILE", tmp_path / "mem.json")
    state = make_state(tmp_path)
    messages: list[str] = []
    code_agent.apply_slash("/memory add pytest convention", state, messages.append)
    assert any("#1" in m for m in messages)
    code_agent.apply_slash("/memory pytest", state, messages.append)
    assert "pytest convention" in state.context


def test_json_format_emits_one_valid_document(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    step = {"n": 0}

    def generate(payload: dict[str, Any]) -> str:
        step["n"] += 1
        if step["n"] == 1:
            return "```read\na.txt\n```"
        return "Changed: nothing\nVerified: read a.txt\nRemaining: none"

    buf = io.StringIO()
    rc = code_agent.run_code_agent(
        generate, task="look", model="m", provider="p", fmt="json",
        output=lambda s: _write(buf, s + "\n"),
    )
    data = json.loads(buf.getvalue())
    assert rc == 0
    assert [e["type"] for e in data["events"]] == ["tool", "final", "session"]
    assert data["events"][0]["tool"] == "read"
    assert "Verified: read a.txt" in data["events"][1]["text"]


def test_ndjson_format_streams_one_event_per_line(tmp_path: Path) -> None:
    def generate(payload: dict[str, Any]) -> str:
        raise RuntimeError("boom")

    buf = io.StringIO()
    rc = code_agent.run_code_agent(
        generate, task="fail", model="m", provider="p", fmt="ndjson",
        output=lambda s: _write(buf, s + "\n"),
    )
    assert rc == 1
    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    events = [json.loads(line) for line in lines]
    assert [e["type"] for e in events] == ["error", "session"]
    assert events[0]["error"] == "boom"


def test_build_context_gathers_history_memory_skills_and_todo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import memory as memory_mod
    import skills as skills_mod

    monkeypatch.setattr(memory_mod, "format_context", lambda q: f"[memory for {q}]")
    monkeypatch.setattr(skills_mod, "catalogue", lambda: "[skill catalogue]")
    state = make_state(
        tmp_path, history="User: old\n", todo="- [ ] step", context="[extra]"
    )
    ctx = code_agent.build_context(state, "do it")
    assert "User: old" in ctx
    assert "[memory for do it]" in ctx
    assert "[skill catalogue]" in ctx
    assert "- [ ] step" in ctx
    assert "Task: do it" in ctx
    short = make_state(tmp_path, short=True)
    assert "[skill catalogue]" not in code_agent.build_context(short, "do it")


def test_resume_restores_todo_and_short(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        code_agent, "load_session",
        lambda name: {
            "history": "User: old\n",
            "metadata": {
                "model": "opencode/x", "todo": "- [x] done", "short": True,
            },
        },
    )
    state = make_state(tmp_path)
    code_agent.load_resume(state, "s", lambda message: None)
    assert state.todo == "- [x] done"
    assert state.short is True


def test_todo_tool_tracks_checklist(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    out = code_agent.execute(
        state, code_agent.ToolCall("todo", "- [ ] one\n- [x] two")
    )
    assert "1/2" in out
    assert state.todo.count("- [") == 2
    assert code_agent.execute(state, code_agent.ToolCall("todo", "")) == state.todo


def test_webfetch_blocks_private_and_non_http_targets(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    blocked = (
        "http://127.0.0.1:8080/",
        "http://localhost/x",
        "file:///etc/passwd",
        "http://user:pass@example.com/",
    )
    for url in blocked:
        out = code_agent.execute(state, code_agent.ToolCall("webfetch", url))
        assert out.startswith("error: blocked or invalid URL"), (url, out)
    assert code_agent.safe_url("https://1.1.1.1/docs") is True


def test_slash_plan_loads_context(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    messages: list[str] = []
    code_agent.apply_slash(
        "/plan fix the bug", state, messages.append, lambda payload: "1. read\n2. edit"
    )
    assert "1. read" in state.context
    assert any("Plan loaded" in message for message in messages)


def test_slash_doctor_and_swarm_use_gated_bash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = make_state(tmp_path)
    commands: list[str] = []

    def fake_tool_bash(st: code_agent.State, cmd: str) -> str:
        commands.append(cmd)
        return "ok output"

    monkeypatch.setattr(code_agent, "tool_bash", fake_tool_bash)
    messages: list[str] = []
    code_agent.apply_slash("/doctor", state, messages.append)
    code_agent.apply_slash("/swarm analyze", state, messages.append)
    assert commands == ["ai doctor", "ai swarm analyze"]
    assert "ok output" in "\n".join(messages)


def test_slash_todo_and_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        code_agent, "list_sessions",
        lambda: [{"name": "s1", "turns": 2, "updated": "now"}],
    )
    state = make_state(tmp_path, todo="- [ ] step")
    messages: list[str] = []
    code_agent.apply_slash("/todo", state, messages.append)
    code_agent.apply_slash("/sessions", state, messages.append)
    assert any("step" in message for message in messages)
    assert any("s1" in message for message in messages)


def test_session_saved_after_each_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    saves: list[tuple[str, dict[str, Any]]] = []

    def fake_save(name: str, hist: str, meta: dict[str, Any] | None = None) -> str:
        saves.append((name, meta or {}))
        return "session.json"

    monkeypatch.setattr(code_agent, "save_session", fake_save)
    lines = iter(["do something", "/exit"])
    code_agent.run_code_agent(
        lambda payload: "done",
        interactive=True,
        cwd=tmp_path,
        input_fn=lambda prompt: next(lines),
        output=lambda message: None,
    )
    assert len(saves) >= 2
    assert "todo" in saves[0][1]


def test_code_system_includes_alpha_coding_contract() -> None:
    assert "```webfetch" in code_agent.CODE_SYSTEM
    assert "```todo" in code_agent.CODE_SYSTEM
    assert "self-review" in code_agent.CODE_SYSTEM


def test_load_resume_latest_picks_newest_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "list_sessions", lambda: [{"name": "newest"}])
    monkeypatch.setattr(
        code_agent, "load_session",
        lambda name: {"history": "User: newest\n", "metadata": {}},
    )
    state = make_state(tmp_path)
    code_agent.load_resume(state, "latest", lambda message: None)
    assert state.session == "newest"


def test_batch_runs_gated_commands_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = make_state(tmp_path)
    commands: list[str] = []

    def fake_bash(st: code_agent.State, command: str) -> str:
        commands.append(command)
        return "blocked: nope" if "rm" in command else f"ok {command}"

    monkeypatch.setattr(code_agent, "tool_bash", fake_bash)
    out = code_agent.tool_batch(state, "echo one\nrm -rf x\necho two")
    assert commands == ["echo one", "rm -rf x"]
    assert "echo two" not in out


def test_multiedit_applies_both_files_with_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(recover_mod, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setenv("AI_BACKUP_DIR", str(tmp_path / "backups"))
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    first.write_text("old A", encoding="utf-8")
    second.write_text("old B", encoding="utf-8")
    body = (
        "a.txt\n---\nold A\n---\nnew A\n===\n"
        "b.txt\n---\nold B\n---\nnew B"
    )
    out = code_agent.execute(
        make_state(tmp_path), code_agent.ToolCall("multiedit", body)
    )
    assert first.read_text(encoding="utf-8") == "new A"
    assert second.read_text(encoding="utf-8") == "new B"
    assert out.count("Edited") == 2


def test_mcp_tool_builds_gated_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    commands: list[str] = []

    def fake_tool_bash(st: code_agent.State, cmd: str) -> str:
        commands.append(cmd)
        return "mcp ok"

    monkeypatch.setattr(code_agent, "tool_bash", fake_tool_bash)
    out = code_agent.execute(
        make_state(tmp_path),
        code_agent.ToolCall("mcp", 'fs read_file {"path": "a.txt"}'),
    )
    assert out == "mcp ok"
    assert commands == ["ai mcp call fs read_file '{\"path\": \"a.txt\"}'"]


def test_mcp_tool_rejects_invalid_json(tmp_path: Path) -> None:
    out = code_agent.execute(
        make_state(tmp_path), code_agent.ToolCall("mcp", "fs read_file {bad")
    )
    assert out.startswith("error: mcp arguments must be valid JSON")


def test_session_search_finds_saved_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "list_sessions", lambda: [{"name": "s1"}])
    monkeypatch.setattr(
        code_agent, "load_session",
        lambda name: {"history": "User: fix the wifi bug\nAssistant: done\n"},
    )
    out = code_agent.tool_session_search(make_state(tmp_path), "wifi bug")
    assert "s1" in out and "wifi bug" in out
    assert code_agent.tool_session_search(make_state(tmp_path), "nothing") == "(no matching sessions)"


def test_slash_mcp_plugins_and_session_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "list_sessions", lambda: [{"name": "s1"}])
    monkeypatch.setattr(
        code_agent, "load_session",
        lambda name: {"history": "User: wifi issue\n"},
    )
    commands: list[str] = []

    def fake_tool_bash(st: code_agent.State, cmd: str) -> str:
        commands.append(cmd)
        return "listed ok"

    monkeypatch.setattr(code_agent, "tool_bash", fake_tool_bash)
    state = make_state(tmp_path)
    messages: list[str] = []
    code_agent.apply_slash("/mcp", state, messages.append)
    code_agent.apply_slash("/plugins", state, messages.append)
    code_agent.apply_slash("/session-search wifi", state, messages.append)
    assert commands == ["ai mcp list", "ai plugins list"]
    assert "wifi issue" in "\n".join(messages)
    assert "wifi issue" in state.context


def test_code_system_lists_new_tools() -> None:
    for block in ("```batch", "```multiedit", "```mcp", "```session_search"):
        assert block in code_agent.CODE_SYSTEM


def test_parse_tool_calls_accepts_underscored_tool_names() -> None:
    prose, calls = code_agent.parse_tool_calls(
        "look\n```session_search\nwifi bug\n```\n```service_ping\nhost\n```"
    )
    assert [call.kind for call in calls] == ["session_search"]
    assert calls[0].body == "wifi bug"
    assert "service_ping" in prose


def test_websearch_parses_ddg_html_and_unwraps_redirect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page = (
        '<div class="result results_links">'
        '<a rel="nofollow" class="result__a" '
        'href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fdocs&amp;rut=abc">'
        'Example &amp; Docs</a>'
        '</div>'
    )
    monkeypatch.setattr(code_agent, "fetch_text", lambda url, timeout=10: page)
    out = code_agent.execute(
        make_state(tmp_path), code_agent.ToolCall("websearch", "example docs")
    )
    assert "Example & Docs" in out
    assert "https://example.com/docs" in out


def test_websearch_falls_back_to_instant_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = json.dumps({
        "Heading": "Example",
        "AbstractText": "A short answer.",
        "AbstractURL": "https://example.org/a",
    })

    def fake_fetch(url: str, timeout: int = 10) -> str:
        if "api.duckduckgo.com" in url:
            return payload
        raise ValueError("blocked")

    monkeypatch.setattr(code_agent, "fetch_text", fake_fetch)
    out = code_agent.tool_websearch(make_state(tmp_path), "example")
    assert "A short answer." in out
    assert "https://example.org/a" in out


def test_websearch_rejects_empty_query_and_private_fetch(tmp_path: Path) -> None:
    out = code_agent.execute(
        make_state(tmp_path), code_agent.ToolCall("websearch", "")
    )
    assert out.startswith("error: websearch needs a query")
    try:
        code_agent.fetch_text("http://127.0.0.1/")
    except ValueError as exc:
        assert "blocked" in str(exc)
    else:
        raise AssertionError("private URL was not blocked")


def test_slash_websearch_loads_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        code_agent, "fetch_text",
        lambda url, timeout=10: '<a class="result__a" href="https://example.com/x">Hit</a>',
    )
    state = make_state(tmp_path)
    messages: list[str] = []
    code_agent.apply_slash("/websearch example", state, messages.append)
    assert "Hit" in state.context


def test_code_system_lists_websearch_block() -> None:
    assert "```websearch" in code_agent.CODE_SYSTEM


def test_websearch_parses_single_quoted_lite_markup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page = (
        "<a href='//duckduckgo.com/l/?uddg=https%3A%2F%2Fa.example%2Fx' "
        "class='result-link'>A title</a>"
        "<td class='result-snippet'>A snippet</td>"
    )
    monkeypatch.setattr(code_agent, "fetch_text", lambda url, timeout=10: page)
    out = code_agent.tool_websearch(make_state(tmp_path), "a title")
    assert "A title" in out
    assert "https://a.example/x" in out
    assert "A snippet" in out


def test_theme_toggles_ansi_colours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(code_agent.COLOR, "enabled", False)
    assert code_agent.paint("Read", "36") == "Read"
    code_agent.apply_slash("/theme color", make_state(tmp_path), lambda message: None)
    assert code_agent.paint("Read", "36") == "\033[36mRead\033[0m"
    code_agent.apply_slash("/theme plain", make_state(tmp_path), lambda message: None)
    assert code_agent.paint("Read", "36") == "Read"


def test_show_call_renders_coloured_bullet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(code_agent.COLOR, "enabled", True)
    messages: list[str] = []
    code_agent.show_call(messages.append, code_agent.ToolCall("read", "a.txt"))
    assert "●" in messages[0]
    assert "\033[36mRead\033[0m" in messages[0]


def test_discover_tools_lists_and_filters(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    out = code_agent.execute(state, code_agent.ToolCall("discover_tools", "web"))
    assert "websearch" in out and "webfetch" in out
    assert "session_search:" not in out
    assert code_agent.tool_discover(state, "nothing-matches") == "(no matching tools)"


def test_bg_and_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "JOBS", {})
    monkeypatch.setattr(code_agent, "JOB_DIR", tmp_path / "jobs")
    state = make_state(tmp_path)
    out = code_agent.execute(state, code_agent.ToolCall("bg", "echo hello"))
    assert out.startswith("Started job1")
    process = code_agent.JOBS["job1"]["process"]
    for _ in range(50):
        if process.poll() is not None:
            break
        import time

        time.sleep(0.05)
    jobs = code_agent.execute(state, code_agent.ToolCall("jobs", ""))
    assert "exit 0" in jobs and "hello" in jobs


def test_slash_tools_and_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "JOBS", {})
    messages: list[str] = []
    code_agent.apply_slash("/tools web", make_state(tmp_path), messages.append)
    assert "websearch" in "\n".join(messages)
    code_agent.apply_slash("/jobs", make_state(tmp_path), messages.append)
    assert "no background jobs" in "\n".join(messages)


def test_slash_initiative_loads_context(tmp_path: Path) -> None:
    state = make_state(tmp_path, history="User: old\n")
    messages: list[str] = []
    code_agent.apply_slash(
        "/initiative", state, messages.append, lambda payload: "1. run tests"
    )
    assert "1. run tests" in state.context
    assert any("Next steps" in message for message in messages)


def test_build_context_respects_prompt_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import memory as memory_mod
    import skills as skills_mod

    monkeypatch.setattr(memory_mod, "format_context", lambda query: "M" * 9000)
    monkeypatch.setattr(skills_mod, "catalogue", lambda: "S" * 9000)
    state = make_state(tmp_path, history="H" * 9000, context="C" * 9000)
    ctx = code_agent.build_context(state, "task")
    assert len(ctx) < 13000
    assert "Task: task" in ctx
    assert code_agent.trim_context(["P", "A", "B", "T"], 3) == ["P", "B", "T"]


# --- AlphaCode parity: lifecycle hooks, auto-poke, self-review --------------

def test_load_hooks_reads_section_and_clamps_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hooks as hooks_mod
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"hooks": {
        "pre_tool": "echo gate", "turn_end": "echo bye",
        "pre_tool_timeout_ms": 999999, "unknown": "ignored",
    }}), encoding="utf-8")
    monkeypatch.setattr(hooks_mod, "CONFIG_PATH", cfg)
    loaded = hooks_mod.load_hooks()
    assert loaded["pre_tool"] == "echo gate"
    assert loaded["turn_end"] == "echo bye"
    assert loaded["pre_tool_timeout_ms"] == 120000
    assert "unknown" not in loaded


def test_load_hooks_missing_config_is_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hooks as hooks_mod
    monkeypatch.setattr(hooks_mod, "CONFIG_PATH", tmp_path / "none.json")
    assert hooks_mod.load_hooks() == {}


def test_run_hook_records_and_blocks_on_pre_tool_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import audit as audit_mod
    import hooks as hooks_mod
    monkeypatch.setattr(hooks_mod, "evaluate", lambda c, assume_yes=False: Decision(True, "ok"))
    recorded: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def _record(*a: Any, **k: Any) -> None:
        recorded.append((a, k))

    monkeypatch.setattr(audit_mod, "record", _record)
    hooks = {"pre_tool": "exit 7", "pre_tool_timeout_ms": 5000}
    result = hooks_mod.run_hook("pre_tool", hooks, cwd=tmp_path)
    assert result["ran"] and result["blocked"] and not result["ok"]
    assert recorded and recorded[-1][1]["meta"]["hook"] == "pre_tool"


def test_run_hook_advisory_hook_never_blocks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hooks as hooks_mod
    monkeypatch.setattr(hooks_mod, "evaluate", lambda c, assume_yes=False: Decision(True, "ok"))
    result = hooks_mod.run_hook("turn_end", {"turn_end": "exit 3"}, cwd=tmp_path)
    assert result["ran"] and not result["ok"] and not result["blocked"]


def test_run_hook_fails_open_on_pre_tool_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hooks as hooks_mod
    monkeypatch.setattr(hooks_mod, "evaluate", lambda c, assume_yes=False: Decision(True, "ok"))
    hooks = {"pre_tool": "sleep 2", "pre_tool_timeout_ms": 1}
    result = hooks_mod.run_hook("pre_tool", hooks, cwd=tmp_path)
    assert result["ran"] and not result["blocked"]
    assert "failing open" in result["output"]


def test_run_hook_gated_command_is_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import hooks as hooks_mod
    monkeypatch.setattr(hooks_mod, "evaluate",
                        lambda c, assume_yes=False: Decision(False, "no permission"))
    result = hooks_mod.run_hook("pre_tool", {"pre_tool": "echo hi"}, cwd=tmp_path)
    assert result["blocked"] and "no permission" in result["output"]


def test_fire_hook_emits_hook_event(tmp_path: Path) -> None:
    state = make_state(tmp_path, hooks={"turn_start": "echo begin"})
    events: list[dict[str, Any]] = []
    result = code_agent.fire_hook(state, "turn_start", lambda *a, **k: events.append(k))
    assert result is False
    assert events and events[0]["hook"] == "turn_start"


def test_run_turn_fires_turn_start_and_turn_end(tmp_path: Path) -> None:
    order: list[str] = []

    def generate(payload: dict[str, Any]) -> str:
        order.append("model")
        return "done, Remaining: none"

    state = make_state(tmp_path, hooks={"turn_start": "echo a", "turn_end": "echo b"})
    orig = code_agent.fire_hook

    def spy(s: code_agent.State, name: str, emit: Callable[..., None] | None, context: str = "") -> bool:
        order.append(name)
        return False

    code_agent.fire_hook = cast(Callable[..., bool], spy)
    try:
        code_agent.run_turn(state, generate, "task", lambda s: None, 5)
    finally:
        code_agent.fire_hook = cast(Callable[..., bool], orig)
    assert order[0] == "turn_start" and order[-1] == "turn_end"


def test_pre_tool_hook_blocks_execution(tmp_path: Path) -> None:
    calls: list[str] = []

    def generate(payload: dict[str, Any]) -> str:
        return "```bash\necho should-not-run\n```"

    def blocked_execute(s: code_agent.State, call: code_agent.ToolCall) -> str:
        calls.append(call.body)
        return "ran"

    def spy(s: code_agent.State, name: str, emit: Callable[..., None] | None, context: str = "") -> bool:
        return name == "pre_tool"

    orig_fire, orig_exec = code_agent.fire_hook, code_agent.execute
    code_agent.fire_hook = cast(Callable[..., bool], spy)
    code_agent.execute = cast(Any, blocked_execute)
    try:
        state = make_state(tmp_path)
        buf = io.StringIO()
        code_agent.run_turn(state, generate, "task", lambda s: _write(buf, s + "\n"), 5)
    finally:
        code_agent.fire_hook = cast(Callable[..., bool], orig_fire)
        code_agent.execute = cast(Any, orig_exec)
    assert calls == []
    assert "blocked by pre_tool hook" in buf.getvalue()


def test_unfinished_report_detection() -> None:
    assert not code_agent._unfinished("Changed: x\nRemaining: none")
    assert not code_agent._unfinished("Remaining: none")
    assert not code_agent._unfinished("Remaining: N/A")
    assert code_agent._unfinished("Remaining: needs tests")
    assert not code_agent._unfinished("no report at all")


def test_auto_poke_follows_up_unfinished_work(tmp_path: Path) -> None:
    replies = ["Changed: a\nVerified: none\nRemaining: add tests",
               "Changed: tests\nVerified: pytest\nRemaining: none"]

    def generate(payload: dict[str, Any]) -> str:
        return replies.pop(0) if replies else "Remaining: none"

    state = make_state(tmp_path, auto_poke=True)
    buf = io.StringIO()
    code_agent.run_turn(state, generate, "task", lambda s: _write(buf, s + "\n"), 5)
    assert state.pokes == 1
    assert "add tests" in buf.getvalue()
    assert "Remaining: none" in buf.getvalue()


def test_auto_poke_capped_at_two(tmp_path: Path) -> None:
    def generate(payload: dict[str, Any]) -> str:
        return "Remaining: still working"

    state = make_state(tmp_path, auto_poke=True)
    code_agent.run_turn(state, generate, "task", lambda s: None, 10)
    assert state.pokes == code_agent.POKE_CAP


def test_auto_poke_off_by_default(tmp_path: Path) -> None:
    def generate(payload: dict[str, Any]) -> str:
        return "Remaining: something"

    state = make_state(tmp_path)
    code_agent.run_turn(state, generate, "task", lambda s: None, 10)
    assert state.pokes == 0


def test_self_review_loads_verdict_into_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "run_command",
                        lambda c: ("diff --git a/x b/x\n+new line", 0))
    state = make_state(tmp_path)

    def generate(payload: dict[str, Any]) -> str:
        assert "Diff:" in payload["prompt"]
        return "no issues"

    buf = io.StringIO()
    code_agent.self_review(state, generate, lambda s: _write(buf, s + "\n"))
    assert "self-review of diff" in state.context
    assert "no issues" in buf.getvalue()


def test_self_review_skips_without_diff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(code_agent, "run_command", lambda c: ("", 1))
    state = make_state(tmp_path)
    buf = io.StringIO()
    code_agent.self_review(state, lambda p: "unused", lambda s: _write(buf, s + "\n"))
    assert "No git diff" in buf.getvalue()
    assert "self-review" not in state.context


def test_slash_autopoke_and_hooks(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    buf = io.StringIO()
    assert code_agent.slash_extras("/autopoke", "", state, lambda s: _write(buf, s + "\n"))
    assert state.auto_poke is True
    assert code_agent.slash_extras("/hooks", "", state, lambda s: _write(buf, s + "\n"))
    assert "No lifecycle hooks" in buf.getvalue()


def test_run_code_agent_honours_session_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    orig = code_agent.persist

    def spy(state: code_agent.State, output: Callable[[str], None] | None = None) -> Path:
        seen["session"] = state.session
        return orig(state, output)

    monkeypatch.setattr(code_agent, "persist", spy)
    code_agent.run_code_agent(
        lambda p: "done", task="x", cwd=tmp_path,
        session="sched-abc123", output=lambda s: None,
    )
    assert seen["session"] == "sched-abc123"


def test_schedule_tool_create_list_cancel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import schedule as sched
    monkeypatch.setattr(sched, "STORE", tmp_path / "sched.json")
    state = make_state(tmp_path)
    created = code_agent.tool_schedule(state, "create 15 review the build")
    assert "Created" in created
    job_id = created.split()[1].rstrip(":")
    listed = code_agent.tool_schedule(state, "list")
    assert job_id in listed and "review the build" in listed
    assert code_agent.tool_schedule(state, f"cancel {job_id}") == "Cancelled"
    assert "cancelled" in code_agent.tool_schedule(state, "list")


def test_schedule_tool_bad_usage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import schedule as sched
    monkeypatch.setattr(sched, "STORE", tmp_path / "sched.json")
    state = make_state(tmp_path)
    assert "error" in code_agent.tool_schedule(state, "create nope text")
    assert "error" in code_agent.tool_schedule(state, "create 5")
    assert "error" in code_agent.tool_schedule(state, "bogus")


def test_slash_schedule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import schedule as sched
    monkeypatch.setattr(sched, "STORE", tmp_path / "sched.json")
    state = make_state(tmp_path)
    buf = io.StringIO()
    assert code_agent.slash_extras("/schedule", "list", state, lambda s: _write(buf, s + "\n"))
    assert "no scheduled tasks" in buf.getvalue()


def test_discover_tools_lists_schedule(tmp_path: Path) -> None:
    state = make_state(tmp_path)
    assert "schedule" in code_agent.tool_discover(state, "")
