"""Tests for `ai doctor` — the health report users paste into bug reports."""

import os
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import doctor  # noqa: E402


def test_knowledge_reports_a_missing_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty index must say what to do, not just print 0."""
    monkeypatch.setenv("AI_KB_PATH", str(tmp_path / "absent.json"))
    info = doctor.check_knowledge()
    assert info["indexed"] == 0
    assert info["catalogue"] > 0
    report = doctor.format_report({"python": doctor.check_python(),
                                   "modules": {}, "server": {"running": False, "url": "x"},
                                   "knowledge": info})
    assert "ai kb build" in report


def test_knowledge_counts_a_built_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import linux_kb

    target = tmp_path / "index.json"
    linux_kb.build_help_index(str(target))
    monkeypatch.setenv("AI_KB_PATH", str(target))
    info = doctor.check_knowledge()
    assert info["indexed"] == info["catalogue"] == linux_kb.command_count()


def test_report_survives_minimal_input() -> None:
    """format_report is called with partial dicts in tests and old JSON dumps."""
    text = doctor.format_report({"python": doctor.check_python(), "modules": {},
                                 "server": {"running": False, "url": "http://x"}})
    assert "ai-cli doctor" in text
    assert "Knowledge:" not in text
    assert "Sandbox:" not in text


def test_knowledge_lists_guides_and_skills() -> None:
    info = doctor.check_knowledge()
    assert info["guides"] and info["guides"] > 20
    assert info["skills"] is None or info["skills"] >= 0


def test_knowledge_counts_commands_installed_here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An index built elsewhere can list commands this machine does not have."""
    import linux_kb

    target = tmp_path / "index.json"
    linux_kb.build_help_index(str(target))
    monkeypatch.setenv("AI_KB_PATH", str(target))
    info = doctor.check_knowledge()
    assert 0 < info["installed"] <= info["catalogue"]
    report = doctor.format_report({"python": doctor.check_python(), "modules": {},
                                   "server": {"running": False, "url": "x"},
                                   "knowledge": info})
    assert "present in PATH" in report


def test_python_requirement_matches_pyproject() -> None:
    """doctor must agree with the installer, not with an older floor."""
    info = doctor.check_python()
    assert info["ok"] is True  # CI runs 3.11+
    assert info["required"] == "3.11+"
    report = doctor.format_report({"python": {"version": "3.10.13", "ok": False,
                                              "required": "3.11+"}})
    assert "need 3.11+" in report


def test_hardware_reports_ram_without_proc(monkeypatch: pytest.MonkeyPatch) -> None:
    """The /proc-only path printed "? GB RAM" on macOS and the BSDs."""
    def no_proc(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no /proc here")

    monkeypatch.setattr("builtins.open", no_proc)
    monkeypatch.setattr(os, "sysconf", lambda name: 4096 if name == "SC_PAGE_SIZE" else 1_048_576)
    info = doctor.check_hardware()
    assert info["ram_gb"] == 4.0


def test_report_includes_sandbox_section() -> None:
    """`ai doctor` must show whether model commands run sandboxed, and how."""
    info = doctor.check_sandbox()
    assert {"enabled", "requested", "network", "status"} <= set(info)
    assert info["status"].startswith("sandbox: ")
    report = doctor.format_report({"python": doctor.check_python(), "modules": {},
                                   "server": {"running": False, "url": "http://x"},
                                   "sandbox": info})
    assert "Sandbox:" in report
