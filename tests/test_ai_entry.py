"""Tests for ai_entry.main: launcher discovery + arg forwarding."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

import ai_entry


def test_uses_bundled_launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launcher = tmp_path / "ai"
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(ai_entry, "__file__", str(tmp_path / "ai_entry.py"))
    with patch("subprocess.call", return_value=7) as call:
        assert ai_entry.main() == 7
    assert call.call_args.args[0][0] == str(launcher)


def test_returns_2_when_launcher_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_entry, "__file__", str(tmp_path / "ai_entry.py"))
    monkeypatch.setattr("os.path.isfile", lambda _p: False)
    assert ai_entry.main() == 2


def test_forwards_argv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "ai").write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(ai_entry, "__file__", str(tmp_path / "ai_entry.py"))
    monkeypatch.setattr("sys.argv", ["ai", "--help", "x"])
    with patch("subprocess.call", return_value=0) as call:
        ai_entry.main()
    assert call.call_args.args[0][1:] == ["--help", "x"]
