"""Tests for the apply_patch parser/applier and its agent tool."""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

import code_agent
import patcher


def _patch(*lines: str) -> str:
    return "\n".join(["*** Begin Patch", *lines, "*** End Patch"])


# --- parsing ---------------------------------------------------------------

def test_parse_update_add_delete() -> None:
    ops = patcher.parse_patch(_patch(
        "*** Update File: a.py",
        "@@",
        " keep",
        "-old",
        "+new",
        "*** Add File: b.py",
        "+line one",
        "+line two",
        "*** Delete File: c.py",
    ))
    assert [op.kind for op in ops] == ["update", "add", "delete"]
    assert [op.path for op in ops] == ["a.py", "b.py", "c.py"]
    assert ops[0].lines == [" keep", "-old", "+new"]
    assert ops[1].lines == ["+line one", "+line two"]


def test_parse_requires_begin_and_end() -> None:
    with pytest.raises(ValueError, match="Begin Patch"):
        patcher.parse_patch("*** Update File: a.py\n*** End Patch")
    with pytest.raises(ValueError, match="End Patch"):
        patcher.parse_patch("*** Begin Patch\n*** Update File: a.py")


def test_parse_rejects_content_before_header() -> None:
    with pytest.raises(ValueError, match="before any file header"):
        patcher.parse_patch(_patch("stray line", "*** Add File: a.py", "+x"))


def test_parse_rejects_empty_patch() -> None:
    with pytest.raises(ValueError, match="no file operations"):
        patcher.parse_patch(_patch())


def test_parse_rejects_missing_path() -> None:
    with pytest.raises(ValueError, match="missing a path"):
        patcher.parse_patch(_patch("*** Add File:  ", "+x"))


# --- applying --------------------------------------------------------------

def test_apply_update_replaces_first_match() -> None:
    original = "alpha\nbeta\ngamma\n"
    out = patcher.apply_update(original, [[" beta", "-gamma", "+delta"]])
    assert out == "alpha\nbeta\ndelta\n"


def test_apply_update_inserts_before_context() -> None:
    original = "one\ntwo\n"
    out = patcher.apply_update(original, [["+zero", " one", " two"]])
    assert out == "zero\none\ntwo\n"


def test_apply_update_preserves_crlf_files() -> None:
    original = "one\r\ntwo\r\n"
    out = patcher.apply_update(original, [["-two", "+three"]])
    assert out == "one\r\nthree\r\n"


def test_apply_update_rejects_missing_old_lines() -> None:
    with pytest.raises(ValueError, match="not found"):
        patcher.apply_update("a\nb\n", [["-zzz", "+yyy"]])


def test_apply_update_rejects_unknown_prefix() -> None:
    with pytest.raises(ValueError, match="invalid patch line"):
        patcher.apply_update("a\n", [["?weird"]])


def test_apply_update_requires_old_or_context() -> None:
    with pytest.raises(ValueError, match="no old/context"):
        patcher.apply_update("a\n", [["+only new"]])


def test_apply_update_applies_several_hunks_in_order() -> None:
    original = "alpha\nbeta\ngamma\ndelta\nepsilon\n"
    hunks = [[" alpha", "-beta", "+BETA"], [" delta", "-epsilon", "+EPSILON"]]
    out = patcher.apply_update(original, hunks)
    assert out == "alpha\nBETA\ngamma\ndelta\nEPSILON\n"


def test_apply_update_names_the_failing_hunk() -> None:
    with pytest.raises(ValueError, match="hunk 2:"):
        patcher.apply_update("a\n", [["-a", "+b"], ["-zzz", "+yyy"]])


def test_parse_splits_hunks_per_file() -> None:
    ops = patcher.parse_patch(_patch(
        "*** Update File: f.py",
        "@@",
        "-a",
        "+b",
        "@@",
        "-c",
        "+d",
    ))
    assert len(ops) == 1
    assert ops[0].hunks == [["-a", "+b"], ["-c", "+d"]]
    assert ops[0].lines == ["-a", "+b", "-c", "+d"]


def test_parse_rejects_update_without_hunks() -> None:
    with pytest.raises(ValueError, match="no hunk lines"):
        patcher.parse_patch(_patch("*** Update File: f.py"))


def test_apply_add_builds_content() -> None:
    assert patcher.apply_add(["+x", "+y"]) == "x\ny\n"


def test_apply_add_requires_only_plus_lines() -> None:
    with pytest.raises(ValueError, match="only '\\+' lines"):
        patcher.apply_add(["+x", "y"])


# --- agent tool ------------------------------------------------------------

def _state(tmp_path: Path, **kw: Any) -> code_agent.State:
    return code_agent.State(
        model="opencode/big-pickle", provider="opencode", cwd=tmp_path, **kw)


def test_tool_apply_patch_updates_adds_and_deletes(tmp_path: Path) -> None:
    (tmp_path / "keep.py").write_text("a\nb\n", encoding="utf-8")
    (tmp_path / "gone.py").write_text("bye\n", encoding="utf-8")
    state = _state(tmp_path)
    report = code_agent.tool_apply_patch(state, _patch(
        "*** Update File: keep.py",
        "-b",
        "+c",
        "*** Add File: fresh.py",
        "+hello",
        "*** Delete File: gone.py",
    ))
    assert "Updated" in report and "Added" in report and "Deleted" in report
    assert (tmp_path / "keep.py").read_text(encoding="utf-8") == "a\nc\n"
    assert (tmp_path / "fresh.py").read_text(encoding="utf-8") == "hello\n"
    assert not (tmp_path / "gone.py").exists()


def test_tool_apply_patch_backs_up_before_writing(
    tmp_path: Path, monkeypatch: Any
) -> None:
    (tmp_path / "f.py").write_text("old\n", encoding="utf-8")
    protected: list[str] = []
    monkeypatch.setattr(
        cast(Any, code_agent).recover, "protect", lambda p: protected.append(p))
    code_agent.tool_apply_patch(_state(tmp_path), _patch(
        "*** Update File: f.py", "-old", "+new"))
    assert protected and protected[0].endswith("f.py")


def test_tool_apply_patch_refuses_to_add_existing_file(tmp_path: Path) -> None:
    (tmp_path / "dup.py").write_text("x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot add existing"):
        code_agent.tool_apply_patch(_state(tmp_path), _patch(
            "*** Add File: dup.py", "+y"))


def test_tool_apply_patch_refuses_to_delete_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cannot delete missing"):
        code_agent.tool_apply_patch(_state(tmp_path), _patch(
            "*** Delete File: nope.py"))


def test_tool_apply_patch_creates_parent_directories(tmp_path: Path) -> None:
    code_agent.tool_apply_patch(_state(tmp_path), _patch(
        "*** Add File: pkg/sub/mod.py", "+x = 1"))
    assert (tmp_path / "pkg" / "sub" / "mod.py").read_text(encoding="utf-8") == "x = 1\n"


def test_tool_apply_patch_outside_project_is_denied(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        code_agent.tool_apply_patch(_state(tmp_path), _patch(
            "*** Add File: ../escape.py", "+x"))


def test_apply_patch_is_dispatched_from_execute(tmp_path: Path) -> None:
    state = _state(tmp_path)
    call = code_agent.ToolCall("apply_patch", _patch(
        "*** Add File: made.py", "+1"))
    result = code_agent.execute(state, call)
    assert "Added" in result
    assert (tmp_path / "made.py").exists()


def test_apply_patch_is_a_known_tool() -> None:
    assert "apply_patch" in code_agent.TOOL_KINDS
    assert "apply_patch" in code_agent.TOOL_DESCRIPTIONS
    assert "apply_patch" in code_agent.CALL_COLORS
    buf = io.StringIO()
    code_agent.show_call(
        cast(Callable[[str], None], buf.write),
        code_agent.ToolCall("apply_patch", "*** Begin Patch"))
    assert "ApplyPatch" in buf.getvalue()


def test_tool_apply_patch_add_then_update_same_file(tmp_path: Path) -> None:
    """One patch may create a file and then refine it in the same block."""
    report = code_agent.tool_apply_patch(_state(tmp_path), _patch(
        "*** Add File: app.py",
        "+def f():",
        "+    return 1",
        "*** Update File: app.py",
        "@@",
        " def f():",
        "-    return 1",
        "+    return 2",
    ))
    assert "Added" in report and "Updated" in report
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "def f():\n    return 2\n"


def test_tool_apply_patch_refuses_to_update_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cannot update missing"):
        code_agent.tool_apply_patch(_state(tmp_path), _patch(
            "*** Update File: nope.py", "-a", "+b"))


def test_tool_apply_patch_multi_hunk_end_to_end(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text("a\nb\nc\nd\n", encoding="utf-8")
    code_agent.tool_apply_patch(_state(tmp_path), _patch(
        "*** Update File: m.py", "@@", "-a", "+A", "@@", "-d", "+D"))
    assert (tmp_path / "m.py").read_text(encoding="utf-8") == "A\nb\nc\nD\n"


def test_parse_tolerates_blank_padding() -> None:
    ops = patcher.parse_patch("\n\n*** Begin Patch\n*** Add File: x.py\n+a\n*** End Patch\n\n")
    assert ops[0].path == "x.py"


def test_tool_apply_patch_add_then_delete_same_file(tmp_path: Path) -> None:
    report = code_agent.tool_apply_patch(_state(tmp_path), _patch(
        "*** Add File: t.py", "+1", "*** Delete File: t.py"))
    assert "Added" in report and "Deleted" in report
    assert not (tmp_path / "t.py").exists()
