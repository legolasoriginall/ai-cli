import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from linux_expert import (  # noqa: E402
    LINUX_EXPERT_SYSTEM_PROMPT,
    build_linux_context,
    get_tool_help,
    needs_help,
    probe_system,
)


def test_system_prompt_covers_linux_domains() -> None:
    text = LINUX_EXPERT_SYSTEM_PROMPT.lower()
    assert "coreutils" in text
    assert "systemd" in text
    assert "networking" in text
    assert "filesystems" in text
    assert "bash command" in text or "fenced block" in text


def test_build_linux_context_contains_task() -> None:
    result = build_linux_context("show disk usage", with_probe=False)
    assert "Task: show disk usage" in result


def test_build_linux_context_with_probe() -> None:
    result = build_linux_context("show disk usage", with_probe=True)
    assert "Task:" in result
    assert "[System probe]" in result


def test_probe_system_returns_something() -> None:
    probe = probe_system()
    assert "Kernel:" in probe or "Arch:" in probe


def test_needs_help_detects_man() -> None:
    assert needs_help("First run man grep to understand flags") == "grep"


def test_needs_help_returns_none_for_normal_response() -> None:
    assert needs_help("```bash\nls -la\n```") is None


def test_get_tool_help_fetches_help() -> None:
    help_text = get_tool_help("grep")
    assert "pattern" in help_text.lower() or "grep" in help_text.lower()
