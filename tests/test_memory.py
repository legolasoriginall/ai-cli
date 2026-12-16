from pathlib import Path
from typing import Any

import memory as mem


def test_add_and_list(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mem, "MEMORY_FILE", tmp_path / "mem.json")
    e = mem.add("User likes Persian")
    assert e["id"] == 1
    assert len(mem.list_memories()) == 1


def test_search(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mem, "MEMORY_FILE", tmp_path / "mem.json")
    mem.add("Ubuntu uses apt")
    mem.add("Arch uses pacman")
    results = mem.search("apt", top_n=5)
    assert any("apt" in r["text"] for r in results)


def test_clear(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mem, "MEMORY_FILE", tmp_path / "mem.json")
    mem.add("x")
    assert mem.clear() is True
    assert mem.list_memories() == []


def test_format_context_empty(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mem, "MEMORY_FILE", tmp_path / "mem.json")
    assert mem.format_context("anything") == ""


def test_format_context_includes_memories(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mem, "MEMORY_FILE", tmp_path / "mem.json")
    mem.add("answer in Persian")
    block = mem.format_context("persian")
    assert "[Long-term memory]" in block
    assert "Persian" in block
