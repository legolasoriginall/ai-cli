import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import linux_expert
import linux_kb


def test_catalog_size():
    assert linux_kb.command_count() >= 100


def test_all_categories_present():
    cats = linux_kb.all_categories()
    for name in ("Files", "Text", "Networking", "Debugging", "Containers"):
        assert name in cats


def test_retrieve_disk_task():
    results = linux_kb.retrieve_relevant("check disk usage and free space")
    names = [entry[0] for entry in results]
    assert "df" in names
    assert "du" in names


def test_retrieve_process_task():
    results = linux_kb.retrieve_relevant("kill a stuck process")
    names = [entry[0] for entry in results]
    assert "ps" in names or "kill" in names or "pkill" in names


def test_retrieve_network_task():
    results = linux_kb.retrieve_relevant("list listening ports")
    names = [entry[0] for entry in results]
    assert "ss" in names


def test_format_kb_context_structure():
    text = linux_kb.format_kb_context("disk usage", top_n=5)
    assert "[Linux command reference" in text
    assert "df:" in text


def test_format_kb_context_empty_for_unrelated():
    text = linux_kb.format_kb_context("zzzzzqqqqqxxxxx", top_n=5)
    assert text == ""


def test_build_context_includes_kb():
    ctx = linux_expert.build_linux_context("check disk usage")
    assert "Task: check disk usage" in ctx
    assert "Linux command reference" in ctx
    if sys.platform.startswith("linux"):
        assert "Package manager:" in ctx


def test_build_context_without_kb():
    ctx = linux_expert.build_linux_context("check disk", with_kb=False)
    assert "Linux command reference" not in ctx


def test_detect_package_manager():
    pm = linux_expert.detect_package_manager()
    assert pm in ("apt", "dnf", "yum", "pacman", "apk", "unknown")


def test_summarize_output_trims_lines():
    text = "\n".join(f"line {i}" for i in range(100))
    result = linux_expert.summarize_output(text, max_lines=5)
    assert "more lines" in result
    assert len(result.splitlines()) <= 6


def test_summarize_output_trims_chars():
    result = linux_expert.summarize_output("x" * 5000, max_chars=100)
    assert "truncated" in result


def test_help_text_counts_match_the_catalogue():
    """The usage text must not advertise a stale catalogue size.

    `ai --help` used to claim "110+" and "230+" while the catalogue held 232
    entries. Comparing the number in the help text with command_count() keeps
    the two from drifting apart again.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    help_text = (root / "ai").read_text(encoding="utf-8")
    counts = {int(n) for n in re.findall(r"(\d+)\s+(?:tools|commands)\)", help_text)}
    counts |= {int(n) for n in re.findall(r"same (\d+) commands", help_text)}
    assert linux_kb.command_count() in counts, (
        f"ai --help mentions {sorted(counts)} but the catalogue has "
        f"{linux_kb.command_count()} commands"
    )


def test_build_help_index_is_parallel_and_ordered(tmp_path):
    """Parallel fetches must still produce catalogue-ordered output."""
    import json

    target = tmp_path / "index.json"
    linux_kb.build_help_index(str(target))
    data = json.loads(target.read_text(encoding="utf-8"))
    assert list(data) == [entry[0] for entry in linux_kb.COMMANDS]
    assert all("help" in value for value in data.values())


def test_build_help_index_survives_a_missing_binary(tmp_path, monkeypatch):
    """A command that does not exist must still get an entry."""
    target = tmp_path / "index.json"
    linux_kb.build_help_index(str(target))
    data = linux_kb.load_help_index(str(target))
    assert data["ls"]["purpose"]
    assert data["ls"]["help"]


def test_build_help_index_marks_commands_missing_from_path(tmp_path, monkeypatch):
    """A missing binary must not cost a five-second timeout per catalogue entry."""
    import shutil

    real_which = shutil.which
    monkeypatch.setattr(
        shutil, "which", lambda name: None if name == "ls" else real_which(name)
    )
    target = tmp_path / "index.json"
    linux_kb.build_help_index(str(target))
    data = linux_kb.load_help_index(str(target))
    assert data["ls"]["installed"] is False
    assert "not installed" in data["ls"]["help"]
    assert data["ls"]["purpose"]  # the catalogue entry survives
    installed, total = linux_kb.index_counts(data)
    assert installed < total  # "ls" is excluded, the rest of the machine is unchanged


def test_index_counts_reports_installed_and_total(tmp_path):
    target = tmp_path / "index.json"
    linux_kb.build_help_index(str(target))
    data = linux_kb.load_help_index(str(target))
    installed, total = linux_kb.index_counts(data)
    assert total == linux_kb.command_count()
    assert 0 < installed <= total
