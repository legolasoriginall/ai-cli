"""Regression tests for the bash launcher (`ai`).

The launcher is where bugs hide: argument parsing, stdin handling and the
`set -euo pipefail` interactions. These tests execute it for real and never
touch the network or a model.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
AI = REPO / "ai"

# The launcher sources env.sh before anything else, and an installed copy in
# /usr/local/lib can point it away from this checkout. An empty env file makes
# it resolve the engine next to `ai`, so these tests exercise the code they
# are supposed to guard.
EMPTY_ENV = Path(tempfile.mkdtemp(prefix="ai-cli-cli-test-")) / "env.sh"
EMPTY_ENV.write_text("# intentionally empty: resolve modules from the repository\n")


def run_ai(
    *args: str,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    full_env = {
        **os.environ,
        "AI_CONFIG_FILE": os.devnull,
        "AI_OFFLINE": "1",
        "AI_ENV_FILE": str(EMPTY_ENV),
    }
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


def test_version_flag_matches_pyproject() -> None:
    result = run_ai("--version")
    assert result.returncode == 0
    version = result.stdout.split()[1]
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{version}"' in pyproject


def test_help_lists_core_commands() -> None:
    result = run_ai("--help")
    assert result.returncode == 0
    for token in ("ai chat", "ai agent", "--command-only", "--execute", "ai doctor"):
        assert token in result.stdout


def test_unknown_option_exits_with_usage_error() -> None:
    result = run_ai("--nope")
    assert result.returncode == 2
    assert "unknown option" in result.stderr


def test_missing_option_value_is_reported() -> None:
    result = run_ai("--model")
    assert result.returncode == 2
    assert "requires a value" in result.stderr


def test_missing_prompt_does_not_hang_on_empty_stdin() -> None:
    result = run_ai(stdin="")
    assert result.returncode == 2
    assert "no prompt" in result.stderr


def test_invalid_max_tokens_rejected() -> None:
    result = run_ai("--max-tokens", "abc", "hello")
    assert result.returncode == 2
    assert "--max-tokens must be" in result.stderr


def test_missing_attachment_is_reported() -> None:
    result = run_ai("-f", "/nonexistent/file.md", "-p", "hi")
    assert result.returncode == 2
    assert "file not found" in result.stderr


def test_checkout_is_not_shadowed_by_a_stale_installed_env(tmp_path: Path) -> None:
    """A repo checkout must use its own modules even if env.sh points elsewhere."""
    stale = tmp_path / "stale-install"
    stale.mkdir()
    (stale / "ai_engine.py").write_text("# stale engine\n", encoding="utf-8")
    env_file = tmp_path / "env.sh"
    env_file.write_text(
        f"export AI_ENGINE={stale / 'ai_engine.py'}\n"
        f"export AI_PYTHON={sys.executable}\n",
        encoding="utf-8",
    )
    result = run_ai("config", "show", env={"AI_ENV_FILE": str(env_file)})
    assert result.returncode == 0, result.stderr
    assert '"provider"' in result.stdout


def test_config_show_prints_json() -> None:
    result = run_ai("config", "show")
    assert result.returncode == 0
    assert '"provider"' in result.stdout


def test_config_set_and_get_roundtrip(tmp_path: Path) -> None:
    cfg = tmp_path / "cfg.json"
    env = {"AI_CONFIG_FILE": str(cfg)}
    assert run_ai("config", "set", "max_tokens", "77", env=env).returncode == 0
    got = run_ai("config", "get", "max_tokens", env=env)
    assert got.stdout.strip() == "77"


def test_config_rejects_unknown_key(tmp_path: Path) -> None:
    result = run_ai("config", "set", "nonsense", "1", env={"AI_CONFIG_FILE": str(tmp_path / "c.json")})
    assert result.returncode == 1


def test_kb_show_explains_an_empty_index(tmp_path: Path) -> None:
    result = run_ai("kb", "show", env={"AI_KB_PATH": str(tmp_path / "missing.json")})
    assert result.returncode == 0
    assert "Indexed commands: 0" in result.stdout
    assert "ai kb build" in result.stdout


def test_kb_path_can_be_overridden(tmp_path: Path) -> None:
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"ls": {"purpose": "list directory contents"}}), encoding="utf-8")
    result = run_ai("kb", "show", env={"AI_KB_PATH": str(index)})
    assert result.returncode == 0
    assert "Indexed commands: 1" in result.stdout
    assert "ls: list directory contents" in result.stdout


def test_session_list_runs(tmp_path: Path) -> None:
    result = run_ai("session", "list", env={"AI_SESSION_DIR": str(tmp_path)})
    assert result.returncode == 0
    assert "No saved sessions" in result.stdout


def test_prompt_save_show_delete(tmp_path: Path) -> None:
    env = {"AI_PROMPT_DIR": str(tmp_path)}
    assert run_ai("prompt", "save", "greet", "hello {{name}}", env=env).returncode == 0
    shown = run_ai("prompt", "run", "greet", "name=world", env=env)
    assert shown.stdout.strip() == "hello world"
    assert run_ai("prompt", "delete", "greet", env=env).returncode == 0
    assert "not found" in run_ai("prompt", "show", "greet", env=env).stdout.lower()


def test_perms_grant_roundtrip(tmp_path: Path) -> None:
    env = {"AI_PERMS_FILE": str(tmp_path / "perms.json")}
    result = run_ai("grant", str(tmp_path / "data"), "write", env=env)
    assert result.returncode == 0
    listing = run_ai("perms", env=env)
    assert "data" in listing.stdout


def test_schedule_prints_cron_line(tmp_path: Path) -> None:
    result = run_ai("protect-schedule", str(tmp_path), "0 * * * *")
    assert result.returncode == 0
    assert "protect-watch" in result.stdout


def test_bash_syntax_is_valid() -> None:
    result = subprocess.run(["bash", "-n", str(AI)], capture_output=True, text=True)
    assert result.returncode == 0


# ---------------------------------------------------------------------------
# Free-AI auto-discovery and pentest, through the real launcher
# ---------------------------------------------------------------------------

def test_help_lists_free_and_pentest() -> None:
    result = run_ai("--help")
    assert result.returncode == 0
    assert "ai free" in result.stdout
    assert "ai pentest" in result.stdout


def test_free_list_is_offline_safe() -> None:
    """--list must not need the network or a model."""
    result = run_ai("free", "--list")
    assert result.returncode == 0
    assert "auto-discovered" in result.stdout
    assert "opencode" in result.stdout and "blockrun" in result.stdout


def test_pentest_help_lists_subcommands() -> None:
    result = run_ai("pentest", "help")
    assert result.returncode == 0
    for token in ("init", "scope", "targets", "run", "scan", "diff", "hints"):
        assert token in result.stdout


def test_pentest_refuses_run_without_a_scope(tmp_path: Path) -> None:
    env = {"AI_PENTEST_SCOPE": str(tmp_path / "missing.json")}
    result = run_ai("pentest", "run", "127.0.0.1", env=env)
    assert result.returncode == 3  # out-of-scope is distinct from "no findings"
    assert "REFUSED" in result.stderr
    assert "ai pentest init" in result.stderr


def test_pentest_init_and_scope_show(tmp_path: Path) -> None:
    scope = tmp_path / "scope.json"
    env = {"AI_PENTEST_SCOPE": str(scope)}
    result = run_ai(
        "pentest", "init", "--host", "127.0.0.1", "--by", "CLI test",
        "--exclude", "127.0.0.9", env=env,
    )
    assert result.returncode == 0, result.stderr
    shown = run_ai("pentest", "scope", "show", env=env)
    assert shown.returncode == 0
    assert "CLI test" in shown.stdout
    assert "127.0.0.9" in shown.stdout  # the exclude survived the round-trip


def test_pentest_targets_sends_no_packets(tmp_path: Path) -> None:
    scope = tmp_path / "scope.json"
    env = {"AI_PENTEST_SCOPE": str(scope)}
    assert run_ai(
        "pentest", "init", "--host", "127.0.0.1/32", "--by", "CLI test", env=env
    ).returncode == 0
    result = run_ai("pentest", "targets", "127.0.0.1/32", env=env)
    assert result.returncode == 0
    assert "1 in-scope host" in result.stdout
    assert "127.0.0.1" in result.stdout


def test_pentest_hints_uses_the_target_scheme(tmp_path: Path) -> None:
    scope = tmp_path / "scope.json"
    env = {"AI_PENTEST_SCOPE": str(scope)}
    assert run_ai(
        "pentest", "init", "--host", "127.0.0.1", "--by", "CLI test", env=env
    ).returncode == 0
    result = run_ai("pentest", "hints", "http://127.0.0.1", env=env)
    assert result.returncode == 0
    assert "nuclei -u http://127.0.0.1/" in result.stdout
    assert "nuclei -u https://127.0.0.1/" not in result.stdout
    assert not any(line.startswith("testssl.sh") for line in result.stdout.splitlines())


# ---------------------------------------------------------------------------
# Linux expertise, autonomous execution and WiFi assessment via the launcher
# ---------------------------------------------------------------------------

def test_help_lists_tools_and_wifi() -> None:
    result = run_ai("--help")
    assert result.returncode == 0
    assert "ai tools" in result.stdout
    assert "ai tool <name>" in result.stdout
    assert "ai wifi" in result.stdout
    assert "ai do" in result.stdout


def test_tools_catalogue_prints_counts() -> None:
    result = run_ai("tools")
    assert result.returncode == 0
    assert "curated Linux commands" in result.stdout
    assert "Wireless" in result.stdout


def test_tool_guide_includes_safety_and_example() -> None:
    result = run_ai("tool", "dd")
    assert result.returncode == 0
    assert "Safety:" in result.stdout
    assert "dd if=" in result.stdout


def test_do_requires_a_task_without_loading_a_model() -> None:
    result = run_ai("do")
    assert result.returncode == 2
    assert "usage: ai auto" in result.stderr


def test_help_documents_free_autopilot_provider() -> None:
    result = run_ai("--help")
    assert result.returncode == 0
    assert "--free" in result.stdout
    assert "ai auto \"task\" --free" in result.stdout


def test_do_free_uses_the_free_generation_path(tmp_path: Path) -> None:
    """`ai do --free` must reach free_ai, not the local model or server."""
    cache = tmp_path / "providers.json"
    cache.write_text(json.dumps({
        "fetched": time.time(),
        "providers": [
            {"name": "opencode", "available": False, "models": [], "reason": "test offline"},
            {"name": "blockrun", "available": False, "models": [], "reason": "test offline"},
        ],
    }), encoding="utf-8")
    env = {
        "AI_FREE_AI_CACHE": str(cache),
        "AI_CHECKPOINT_FILE": str(tmp_path / "checkpoint.json"),
    }
    result = run_ai("do", "say hi", "--free", "--dry-run", env=env, timeout=30)
    assert result.returncode == 1
    # This message comes only from free_ai.generate_for_agent, so it proves the
    # launcher selected the free path without loading a local model.
    assert "no free provider answered" in result.stdout
    assert "leave this host" in result.stderr


def test_wifi_help_names_the_active_boundary() -> None:
    result = run_ai("wifi", "help")
    assert result.returncode == 0
    assert "PASSIVE" in result.stdout
    assert "Deauth" in result.stdout


def test_wifi_active_is_refused_without_a_radio() -> None:
    result = run_ai("wifi", "active", "deauth")
    assert result.returncode == 0
    assert "not implemented" in result.stdout


def test_wifi_scan_and_audit_from_saved_output(tmp_path: Path) -> None:
    scope = tmp_path / "wifi-scope.json"
    cache = tmp_path / "wifi-scan.json"
    sample = tmp_path / "iw.txt"
    sample.write_text(
        "BSS aa:bb:cc:dd:ee:01(on wlan0)\n"
        " freq: 2437\n"
        " signal: -45.00 dBm\n"
        " SSID: HomeNet\n"
        " DS Parameter set: channel 6\n"
        " RSN: * Version: 1\n"
    )
    env = {"AI_WIFI_SCOPE": str(scope), "AI_WIFI_SCAN_CACHE": str(cache)}
    assert run_ai("wifi", "init", "--ssid", "HomeNet", "--by", "CLI test", env=env).returncode == 0
    scanned = run_ai("wifi", "scan", "--from", str(sample), env=env)
    assert scanned.returncode == 0
    assert "IN SCOPE" in scanned.stdout
    audited = run_ai("wifi", "audit", "HomeNet", env=env)
    assert audited.returncode == 0
    assert "WiFi configuration audit" in audited.stdout


def test_wifi_audit_refuses_an_out_of_scope_network(tmp_path: Path) -> None:
    scope = tmp_path / "wifi-scope.json"
    cache = tmp_path / "wifi-scan.json"
    sample = tmp_path / "iw.txt"
    sample.write_text("BSS 00:11:22:33:44:55(on wlan0)\n SSID: Neighbour\n")
    env = {"AI_WIFI_SCOPE": str(scope), "AI_WIFI_SCAN_CACHE": str(cache)}
    assert run_ai("wifi", "init", "--ssid", "HomeNet", "--by", "CLI test", env=env).returncode == 0
    assert run_ai("wifi", "scan", "--from", str(sample), env=env).returncode == 0
    result = run_ai("wifi", "audit", "Neighbour", env=env)
    assert result.returncode == 3
    assert "REFUSED" in result.stderr


def test_wifi_diff_compares_two_scan_files(tmp_path: Path) -> None:
    """`ai wifi diff` is the way a user confirms a fix actually landed."""
    before = tmp_path / "before.txt"
    after = tmp_path / "after.txt"
    before.write_text(
        "BSS aa:bb:cc:dd:ee:01(on wlan0)\n"
        "\tcapability: ESS Privacy (0x0411)\n"
        "\tSSID: HomeNet\n"
        "\tRSN:\t * Version: 1\n"
        "\t\t * Capabilities: 16-PTKSA-RC 1-GTKSA-RC MFP-capable (0x008c)\n",
        encoding="utf-8",
    )
    after.write_text(
        before.read_text(encoding="utf-8").replace("MFP-capable", "MFP-required"),
        encoding="utf-8",
    )
    result = run_ai("wifi", "diff", str(before), str(after))
    assert result.returncode == 0, result.stderr
    assert "pmf_required False → True" in result.stdout
    assert "1 improved" in result.stdout


def test_wifi_diff_requires_a_before_file() -> None:
    result = run_ai("wifi", "diff")
    assert result.returncode == 2
    assert "usage: ai wifi diff" in result.stderr


def test_kb_build_reports_how_many_commands_are_installed(tmp_path: Path) -> None:
    """A build on a minimal machine must say why most help text is a placeholder."""
    result = run_ai("kb", "build", env={"AI_KB_PATH": str(tmp_path / "index.json")})
    assert result.returncode == 0, result.stderr
    assert "Building help index for" in result.stdout
    assert "Installed here:" in result.stdout
    show = run_ai("kb", "show", env={"AI_KB_PATH": str(tmp_path / "index.json")})
    assert "Installed here:" in show.stdout


def test_help_lists_claude_code_mode() -> None:
    result = run_ai("--help")
    assert result.returncode == 0
    assert "ai code" in result.stdout
    assert "Claude Code-style" in result.stdout


def test_empty_piped_stdin_still_errors_not_repl() -> None:
    # The interactive REPL must never swallow a script's empty stdin.
    result = run_ai(stdin="")
    assert result.returncode == 2
    assert "no prompt" in result.stderr


def test_help_lists_code_agent_output_modes() -> None:
    result = run_ai("--help")
    assert result.returncode == 0
    assert "--short" in result.stdout
    assert "--json|--ndjson" in result.stdout


def test_code_short_ndjson_emits_machine_readable_events() -> None:
    result = run_ai("code", "--short", "--ndjson", "say hi")
    assert result.returncode in (0, 1)
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines, result.stderr
    events = [json.loads(line) for line in lines]
    assert any(event["type"] in ("error", "final") for event in events)


def test_code_resume_flag_reaches_agent(tmp_path: Path) -> None:
    (tmp_path / "resume-test.json").write_text(
        json.dumps({"history": "User: old\n", "metadata": {}}), encoding="utf-8"
    )
    result = run_ai(
        "code", "--resume", "resume-test", "--ndjson", "continue",
        env={"AI_SESSION_DIR": str(tmp_path)},
    )
    assert "No saved session named" not in result.stdout
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines and all(json.loads(line)["type"] in ("error", "final", "session") for line in lines)


def test_code_repl_alias_and_bare_resume(tmp_path: Path) -> None:
    (tmp_path / "newest.json").write_text(
        json.dumps({"history": "User: old\n", "metadata": {}}), encoding="utf-8"
    )
    result = run_ai(
        "repl", "--resume", "--ndjson", "continue",
        env={"AI_SESSION_DIR": str(tmp_path)},
    )
    assert "No saved sessions" not in result.stdout
    assert "No saved session named" not in result.stdout
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines and all(json.loads(line)["type"] in ("error", "final", "session") for line in lines)
