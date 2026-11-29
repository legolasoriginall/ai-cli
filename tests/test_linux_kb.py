import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import linux_kb  # noqa: E402
import linux_expert  # noqa: E402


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
