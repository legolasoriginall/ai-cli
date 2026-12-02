"""Regression tests for the bash launcher (`ai`).

The launcher is where bugs hide: argument parsing, stdin handling and the
`set -euo pipefail` interactions. These tests execute it for real and never
touch the network or a model.
"""

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
AI = REPO / "ai"


def run_ai(*args, stdin=None, env=None, timeout=60):
    full_env = {**os.environ, "AI_CONFIG_FILE": os.devnull, "AI_OFFLINE": "1"}
    full_env.update(env or {})
    return subprocess.run(
        ["bash", str(AI), *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=full_env,
        cwd=str(REPO),
    )


def test_version_flag_matches_pyproject():
    result = run_ai("--version")
    assert result.returncode == 0
    version = result.stdout.split()[1]
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{version}"' in pyproject


def test_help_lists_core_commands():
    result = run_ai("--help")
    assert result.returncode == 0
    for token in ("ai chat", "ai agent", "--command-only", "--execute", "ai doctor"):
        assert token in result.stdout


def test_unknown_option_exits_with_usage_error():
    result = run_ai("--nope")
    assert result.returncode == 2
    assert "unknown option" in result.stderr


def test_missing_option_value_is_reported():
    result = run_ai("--model")
    assert result.returncode == 2
    assert "requires a value" in result.stderr


def test_missing_prompt_does_not_hang_on_empty_stdin():
    result = run_ai(stdin="")
    assert result.returncode == 2
    assert "no prompt" in result.stderr


def test_invalid_max_tokens_rejected():
    result = run_ai("--max-tokens", "abc", "hello")
    assert result.returncode == 2
    assert "--max-tokens must be" in result.stderr


def test_missing_attachment_is_reported():
    result = run_ai("-f", "/nonexistent/file.md", "-p", "hi")
    assert result.returncode == 2
    assert "file not found" in result.stderr


def test_config_show_prints_json():
    result = run_ai("config", "show")
    assert result.returncode == 0
    assert '"provider"' in result.stdout


def test_config_set_and_get_roundtrip(tmp_path):
    cfg = tmp_path / "cfg.json"
    env = {"AI_CONFIG_FILE": str(cfg)}
    assert run_ai("config", "set", "max_tokens", "77", env=env).returncode == 0
    got = run_ai("config", "get", "max_tokens", env=env)
    assert got.stdout.strip() == "77"


def test_config_rejects_unknown_key(tmp_path):
    result = run_ai("config", "set", "nonsense", "1", env={"AI_CONFIG_FILE": str(tmp_path / "c.json")})
    assert result.returncode == 1


def test_session_list_runs(tmp_path):
    result = run_ai("session", "list", env={"AI_SESSION_DIR": str(tmp_path)})
    assert result.returncode == 0
    assert "No saved sessions" in result.stdout


def test_prompt_save_show_delete(tmp_path):
    env = {"AI_PROMPT_DIR": str(tmp_path)}
    assert run_ai("prompt", "save", "greet", "hello {{name}}", env=env).returncode == 0
    shown = run_ai("prompt", "run", "greet", "name=world", env=env)
    assert shown.stdout.strip() == "hello world"
    assert run_ai("prompt", "delete", "greet", env=env).returncode == 0
    assert "not found" in run_ai("prompt", "show", "greet", env=env).stdout.lower()


def test_perms_grant_roundtrip(tmp_path):
    env = {"AI_PERMS_FILE": str(tmp_path / "perms.json")}
    result = run_ai("grant", str(tmp_path / "data"), "write", env=env)
    assert result.returncode == 0
    listing = run_ai("perms", env=env)
    assert "data" in listing.stdout


def test_schedule_prints_cron_line(tmp_path):
    result = run_ai("protect-schedule", str(tmp_path), "0 * * * *")
    assert result.returncode == 0
    assert "protect-watch" in result.stdout


def test_bash_syntax_is_valid():
    result = subprocess.run(["bash", "-n", str(AI)], capture_output=True, text=True)
    assert result.returncode == 0
