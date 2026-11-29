import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai_utils import (  # noqa: E402
    build_full_prompt,
    command_only_prompt,
    extract_bash_command,
    wrap_system_prompt,
)


def test_build_full_prompt_without_history():
    assert build_full_prompt("hello") == "hello"


def test_build_full_prompt_with_history():
    result = build_full_prompt("hi", "User: a\nAssistant: b\n")
    assert result == "User: a\nAssistant: b\nUser: hi\nAssistant:"


def test_extract_bash_command_from_fenced_block():
    output = "Here is the command:\n```bash\nls -la\n```\nDone."
    assert extract_bash_command(output) == "ls -la"


def test_extract_bash_command_falls_back_to_plausible_line():
    # The new extractor prefers a line that looks like a real command.
    assert extract_bash_command("\n  echo hi  \nsecond\n") == "echo hi"


def test_extract_bash_command_skips_explanations():
    text = "Certainly! Here is the command:\nuname -r\nHope that helps."
    assert extract_bash_command(text) == "uname -r"


def test_command_only_prompt_mentions_bash():
    assert "bash shell command" in command_only_prompt("list files")


def test_wrap_system_prompt():
    result = wrap_system_prompt("You are helpful", "hi")
    assert result.startswith("System: You are helpful")
    assert "User: hi" in result


def test_wrap_system_prompt_empty():
    assert wrap_system_prompt("", "hi") == "hi"
