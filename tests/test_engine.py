import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai_utils import (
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


def test_extract_bash_command_trims_prose_glued_to_command():
    # Seen in `ai auto`: the model appended a sentence inside the fence. The
    # extra words would have changed what actually ran.
    output = (
        "```bash\n"
        "sudo reboot Now that your system is about to be restarted, lets ensure it boots.\n"
        "```"
    )
    assert extract_bash_command(output) == "sudo reboot"


def test_extract_bash_command_keeps_uppercase_arguments():
    # A capitalised argument is not prose; do not truncate real commands.
    assert extract_bash_command("```bash\ngrep -r Error /var/log\n```") == "grep -r Error /var/log"


def test_extract_bash_command_keeps_flags_and_quotes():
    assert extract_bash_command('```bash\necho "hello World test"\n```') == 'echo "hello World test"'
    assert (
        extract_bash_command("```bash\njournalctl -u nginx --since today\n```")
        == "journalctl -u nginx --since today"
    )


def test_command_only_prompt_mentions_bash():
    assert "bash shell command" in command_only_prompt("list files")


def test_wrap_system_prompt():
    result = wrap_system_prompt("You are helpful", "hi")
    assert result.startswith("System: You are helpful")
    assert "User: hi" in result


def test_wrap_system_prompt_empty():
    assert wrap_system_prompt("", "hi") == "hi"


def test_offline_kwargs_are_empty_by_default(monkeypatch):
    import ai_engine

    monkeypatch.delenv("AI_OFFLINE", raising=False)
    assert ai_engine.offline_kwargs() == {}
    for value in ("1", "true", "YES"):
        monkeypatch.setenv("AI_OFFLINE", value)
        assert ai_engine.offline_kwargs() == {"local_files_only": True}


def test_offline_mode_refuses_to_download_an_uncached_model(monkeypatch, capsys):
    """AI_OFFLINE must fail fast instead of hanging on the HF Hub."""
    import ai_engine

    def refuse(*args, **kwargs):
        assert kwargs.get("local_files_only") is True
        raise OSError("model not cached")

    fake = types.ModuleType("transformers")
    fake.AutoTokenizer = types.SimpleNamespace(from_pretrained=refuse)
    fake.AutoModelForCausalLM = types.SimpleNamespace(from_pretrained=refuse)
    fake.pipeline = refuse
    monkeypatch.setitem(sys.modules, "transformers", fake)
    monkeypatch.setattr(ai_engine, "_dtype_from_env", lambda: "float32")
    monkeypatch.setenv("AI_OFFLINE", "1")

    with pytest.raises(SystemExit) as exc:
        ai_engine.load_model("not-cached")
    assert exc.value.code == 1
    assert "not cached locally" in capsys.readouterr().err


def test_batch_generate_with_timeout_returns_the_answer(monkeypatch):
    import ai_engine

    monkeypatch.setattr(
        ai_engine, "batch_generate", lambda *args: "```bash\nuname -r\n```"
    )
    assert (
        ai_engine.batch_generate_with_timeout("m", "p", 80, 0.8, 0.95, 2)
        == "```bash\nuname -r\n```"
    )


def test_batch_generate_with_timeout_propagates_model_errors(monkeypatch):
    import ai_engine

    def explode(*args):
        raise RuntimeError("model refused")

    monkeypatch.setattr(ai_engine, "batch_generate", explode)
    try:
        ai_engine.batch_generate_with_timeout("m", "p", 80, 0.8, 0.95, 2)
    except RuntimeError as exc:
        assert "model refused" in str(exc)
    else:
        raise AssertionError("a model error must reach the caller")


def test_batch_generate_with_timeout_fails_fast_on_a_hung_model(monkeypatch):
    import time

    import ai_engine

    def hang(*args):
        time.sleep(0.3)
        return "too late"

    monkeypatch.setattr(ai_engine, "batch_generate", hang)
    started = time.monotonic()
    try:
        ai_engine.batch_generate_with_timeout("m", "p", 80, 0.8, 0.95, 0.02)
    except TimeoutError as exc:
        assert "--free" in str(exc)
    else:
        raise AssertionError("a hung model must raise TimeoutError")
    assert time.monotonic() - started < 0.25
