"""Regression tests for the shell entry points (`ai`, `install.sh`).

These tests never download models or dependencies. Most run the installer
against a stub Python interpreter; one smoke test uses a real venv created
with --without-pip and import stubs, so the pip bootstrap is exercised for real.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _function_block(text: str, name: str) -> str:
    """Return the body of a shell function, refusing to guess if it is ambiguous.

    `text.index` silently returns the *first* match. When `ai` defined
    `run_agent` twice, this helper inspected the dead guarded copy while the
    live unguarded one shipped — the safety test passed and the hole stayed
    open (issue #4). A duplicated definition is now a hard failure here.
    """
    pattern = re.compile(rf"^{re.escape(name)}\(\) \{{", re.MULTILINE)
    matches = list(pattern.finditer(text))
    if not matches:
        raise AssertionError(f"{name}() not found")
    if len(matches) > 1:
        lines = ", ".join(str(text[: m.start()].count("\n") + 1) for m in matches)
        raise AssertionError(
            f"{name}() is defined {len(matches)} times (lines {lines}); "
            "bash keeps the last one, so this test cannot know which body ships"
        )
    start = matches[0].start()
    end = text.index("\n}\n", start) + 3
    return text[start:end]


def test_shell_scripts_parse() -> None:
    for name in ("ai", "run", "install.sh"):
        result = subprocess.run(
            ["bash", "-n", str(ROOT / name)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"{name}: {result.stderr}"


def test_help_version_matches_version_constant(tmp_path: Path) -> None:
    text = (ROOT / "ai").read_text(encoding="utf-8")
    version = re.search(r'^VERSION="([^"]+)"', text, re.MULTILINE)
    assert version, "VERSION assignment not found in ai"

    env = os.environ.copy()
    env["AI_ENV_FILE"] = str(tmp_path / "empty.env")
    (tmp_path / "empty.env").write_text("", encoding="utf-8")
    env["AI_CONFIG_FILE"] = str(tmp_path / "missing.json")
    # Pin the engine/interpreter so a system-wide install cannot change the result.
    env["AI_ENGINE"] = str(ROOT / "ai_engine.py")
    env["AI_PYTHON"] = sys.executable

    result = subprocess.run(
        [str(ROOT / "ai"), "--help"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert f"(v{version.group(1)})" in result.stdout


def test_linux_agent_uses_full_token_budget() -> None:
    """`ai linux` used to pass 12 max tokens, truncating every command."""
    text = (ROOT / "ai").read_text(encoding="utf-8")
    default = re.search(
        r'^LINUX_MAX_TOKENS="\$\{AI_LINUX_MAX_TOKENS:-(\d+)\}"',
        text,
        re.MULTILINE,
    )
    assert default, "LINUX_MAX_TOKENS default not found in ai"
    assert int(default.group(1)) >= 128

    block = _function_block(text, "run_linux_agent")
    assert 'call_engine "$context" "$LINUX_MAX_TOKENS"' in block
    assert not re.search(r'call_engine "\$context" \d+', block), (
        "ai linux must not use a hard-coded token budget"
    )


def test_linux_agent_builds_context_from_task_argument() -> None:
    """The context must come from the task argument, not a global prompt."""
    text = (ROOT / "ai").read_text(encoding="utf-8")
    block = _function_block(text, "run_linux_agent")
    assert '"$LIB_DIR" "$task"' in block
    assert '"$LIB_DIR" "$PROMPT"' not in block


# ---------- install.sh (stubbed Python, no network) ----------

FAKE_PYTHON3 = """#!/usr/bin/env bash
set -euo pipefail
echo "python3 $*" >> "${FAKE_LOG:?}"
if [[ "${1:-}" == "-m" && "${2:-}" == "venv" ]]; then
    if [[ "${3:-}" == "--help" ]]; then exit 0; fi
    mkdir -p "$3/bin"
    cp "${FAKE_VENV_PY:?}" "$3/bin/python"
    chmod +x "$3/bin/python"
    exit 0
fi
if [[ "${1:-}" == "-c" ]]; then
    if [[ "${FAKE_OLD_PYTHON:-0}" == "1" ]]; then exit 1; fi
    exit 0
fi
exit 1
"""

FAKE_VENV_PY = """#!/usr/bin/env bash
set -euo pipefail
MARK="${FAKE_PIP_MARK:-}"
pip_ok() { [[ -z "$MARK" || -f "$MARK" ]]; }
if [[ "${1:-}" == "-c" ]]; then
    if [[ "${FAKE_VENV_OLD:-0}" == "1" ]]; then exit 1; fi
    exit 0
fi
if [[ "${1:-}" == "-m" && "${2:-}" == "ensurepip" ]]; then
    if [[ "${FAKE_ENSUREPIP_FAIL:-0}" == "1" ]]; then exit 1; fi
    [[ -n "$MARK" ]] && touch "$MARK"
    exit 0
fi
if [[ "${1:-}" == "-m" && "${2:-}" == "pip" ]]; then
    shift 2
    if ! pip_ok; then
        echo "No module named pip" >&2
        exit 1
    fi
    echo "pip $*" >> "${FAKE_LOG:?}"
    if [[ "${1:-}" == "check" && "${FAKE_PIP_CHECK_FAIL:-0}" == "1" && \
          ! -f "${FAKE_PIP_CHECK_MARK:?}" ]]; then
        touch "$FAKE_PIP_CHECK_MARK"
        exit 1
    fi
    exit 0
fi
# get-pip.py is executed as a script path, not with -m.
if [[ "${1:-}" == *get-pip*.py ]]; then
    [[ -n "$MARK" ]] && touch "$MARK"
    exit 0
fi
exit 0
"""

# Creates a REAL --without-pip venv, then drops import stubs into it so the
# installer's dependency check passes without downloading torch. This is the
# closest CI gets to the Debian failure the user actually hit.
REAL_VENV_PYTHON3 = """#!/usr/bin/env bash
set -euo pipefail
echo "python3 $*" >> "${FAKE_LOG:?}"
if [[ "${1:-}" == "-m" && "${2:-}" == "venv" ]]; then
    if [[ "${3:-}" == "--help" ]]; then exit 0; fi
    "${AI_CLI_REAL_PYTHON:?}" -m venv --without-pip "$3"
    site_dir=$(echo "$3"/lib/python*/site-packages)
    for mod in torch transformers huggingface_hub regex numpy tokenizers safetensors; do
        printf '# installer smoke-test stub\\n' > "$site_dir/$mod.py"
    done
    exit 0
fi
if [[ "${1:-}" == "-c" ]]; then exit 0; fi
exit 1
"""

FAKE_CURL = """#!/usr/bin/env bash
set -euo pipefail
[[ "${FAKE_CURL_FAIL:-0}" == "1" ]] && exit 1
out=""
while [[ $# -gt 0 ]]; do
    if [[ "$1" == "-o" ]]; then out="${2:-}"; shift 2; else shift; fi
done
[[ -n "$out" ]] && printf '#!/usr/bin/env bash\\nexit 0\\n' > "$out"
exit 0
"""


def _installer_env(
    tmp_path: Path,
    *,
    old_python: bool,
    repair_pip_check: bool,
    legacy_slim: bool,
    no_pip: bool,
    ensurepip_fail: bool,
    curl_fail: bool,
    skip_preflight: bool,
    lite: str | None,
) -> dict[str, str]:
    env = os.environ.copy()
    env["PATH"] = f"{tmp_path / 'fakebin'}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_LOG"] = str(tmp_path / "calls.log")
    env["FAKE_VENV_PY"] = str(tmp_path / "fake_venv_python")
    env["PREFIX"] = str(tmp_path / "prefix")
    env["AI_CLI_VENV"] = str(tmp_path / "venv")
    env.pop("AI_CLI_SLIM", None)
    if legacy_slim:
        env["AI_CLI_SLIM"] = "1"
    if old_python:
        env["FAKE_OLD_PYTHON"] = "1"
    if repair_pip_check:
        env["FAKE_PIP_CHECK_FAIL"] = "1"
        env["FAKE_PIP_CHECK_MARK"] = str(tmp_path / "pipcheck.mark")
    if no_pip:
        # Absence of the marker means `python -m pip` prints "No module named pip".
        env["FAKE_PIP_MARK"] = str(tmp_path / "venv-pip.available")
    if ensurepip_fail:
        env["FAKE_ENSUREPIP_FAIL"] = "1"
    if curl_fail:
        env["FAKE_CURL_FAIL"] = "1"
    if skip_preflight:
        env["AI_CLI_SKIP_PREFLIGHT"] = "1"
    if lite is not None:
        env["AI_CLI_LITE"] = lite
    return env


def _installer_fakebin(tmp_path: Path, real_venv: bool) -> None:
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    _write_executable(tmp_path / "fake_venv_python", FAKE_VENV_PY)
    _write_executable(
        fakebin / "python3",
        REAL_VENV_PYTHON3 if real_venv else FAKE_PYTHON3,
    )
    _write_executable(fakebin / "curl", FAKE_CURL)
    (tmp_path / "calls.log").write_text("", encoding="utf-8")


def _run_installer(
    tmp_path: Path,
    *,
    old_python: bool = False,
    old_venv: bool = False,
    repair_pip_check: bool = False,
    legacy_slim: bool = False,
    no_pip: bool = False,
    ensurepip_fail: bool = False,
    curl_fail: bool = False,
    skip_preflight: bool = False,
    real_venv: bool = False,
    lite: str | None = None,
) -> tuple[subprocess.CompletedProcess, str]:
    _installer_fakebin(tmp_path, real_venv)
    log = tmp_path / "calls.log"
    if old_venv:
        (tmp_path / "venv" / "bin").mkdir(parents=True)
        _write_executable(tmp_path / "venv" / "bin" / "python", FAKE_VENV_PY)

    env = _installer_env(
        tmp_path,
        old_python=old_python,
        repair_pip_check=repair_pip_check,
        legacy_slim=legacy_slim,
        no_pip=no_pip,
        ensurepip_fail=ensurepip_fail,
        curl_fail=curl_fail,
        skip_preflight=skip_preflight,
        lite=lite,
    )
    if old_venv:
        env["FAKE_VENV_OLD"] = "1"
    if real_venv:
        env["AI_CLI_REAL_PYTHON"] = sys.executable
    result = subprocess.run(
        ["bash", "install.sh"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return result, log.read_text(encoding="utf-8")


def test_installer_default_keeps_torch_dependencies(tmp_path: Path) -> None:
    """Default install must not remove sympy/networkx (torch 2.15 needs them)."""
    result, calls = _run_installer(tmp_path)
    assert result.returncode == 0, result.stderr

    prefix = tmp_path / "prefix"
    assert (prefix / "bin" / "ai").is_file()
    assert (prefix / "lib" / "ai" / "ai_engine.py").is_file()
    assert "AI_PYTHON=" in (prefix / "lib" / "ai" / "env.sh").read_text(encoding="utf-8")

    assert "pip uninstall" not in calls
    assert calls.count("pip check") == 1


def test_installer_rejects_python_310(tmp_path: Path) -> None:
    """torch 2.15 has no 3.10 wheels; fail early with a clear message."""
    result, _ = _run_installer(tmp_path, old_python=True)
    assert result.returncode != 0
    assert "Python 3.11+" in result.stderr
    assert not (tmp_path / "venv" / "bin" / "python").exists()


def test_installer_rejects_old_reused_venv(tmp_path: Path) -> None:
    """An existing 3.10 venv must be refused before dependencies are touched."""
    result, calls = _run_installer(tmp_path, old_venv=True)
    assert result.returncode != 0
    assert "existing virtualenv" in result.stderr
    assert "pip check" not in calls


def test_installer_repairs_broken_dependencies(tmp_path: Path) -> None:
    """A venv left broken by the old slim mode is repaired, not aborted."""
    result, calls = _run_installer(tmp_path, repair_pip_check=True)
    assert result.returncode == 0, result.stderr
    assert "reinstalling requirements to repair" in result.stderr
    assert calls.count("pip check") == 2


def test_installer_ignores_legacy_slim_flag(tmp_path: Path) -> None:
    """AI_CLI_SLIM=1 must no longer remove torch's required dependencies."""
    result, calls = _run_installer(tmp_path, legacy_slim=True)
    assert result.returncode == 0, result.stderr
    assert "pip uninstall" not in calls
    assert calls.count("pip check") == 1


def test_installer_restores_pip_with_ensurepip(tmp_path: Path) -> None:
    """A pip-less venv (no python3-venv on Debian) must be repaired, not retried."""
    result, calls = _run_installer(tmp_path, no_pip=True)
    assert result.returncode == 0, result.stderr
    assert "pip restored with ensurepip" in result.stderr
    assert "No module named pip" not in result.stderr
    assert calls.count("pip check") == 1


def test_installer_restores_pip_with_get_pip_when_ensurepip_is_missing(tmp_path: Path) -> None:
    """get-pip.py is the fallback when the distro stripped ensurepip."""
    result, calls = _run_installer(tmp_path, no_pip=True, ensurepip_fail=True)
    assert result.returncode == 0, result.stderr
    assert "pip restored with get-pip.py" in result.stderr
    assert calls.count("pip check") == 1


def test_installer_smoke_test_with_a_real_pip_less_venv(tmp_path: Path) -> None:
    """Exit-0 venv without pip is repaired by real ensurepip, then installed."""
    result, calls = _run_installer(tmp_path, real_venv=True)
    assert result.returncode == 0, result.stderr
    assert "pip restored with ensurepip" in result.stderr
    assert "after 4 attempts" not in result.stderr
    assert (tmp_path / "prefix" / "bin" / "ai").is_file()
    venv_py = tmp_path / "venv" / "bin" / "python"
    pip_check = subprocess.run(
        [str(venv_py), "-m", "pip", "--version"],
        capture_output=True, text=True, check=False,
    )
    assert pip_check.returncode == 0, pip_check.stderr


def test_installer_falls_back_to_lite_when_both_indexes_are_unreachable(tmp_path: Path) -> None:
    """A dead mirror must not burn pip retries: install the usable CLI first."""
    result, calls = _run_installer(tmp_path, curl_fail=True)
    assert result.returncode == 0, result.stderr
    assert "Lite install" in result.stdout
    assert "pip install" not in calls


def test_installer_full_mode_fails_fast_when_both_indexes_are_unreachable(tmp_path: Path) -> None:
    """An explicit AI_CLI_LITE=0 still fails early with an actionable message."""
    result, calls = _run_installer(tmp_path, curl_fail=True, lite="0")
    assert result.returncode != 0
    assert "neither" in result.stderr
    assert "AI_CLI_SKIP_PREFLIGHT" in result.stderr
    assert "pip install" not in calls


def test_installer_preflight_can_be_skipped(tmp_path: Path) -> None:
    """Offline/proxy users can let pip try even when curl cannot see the index."""
    result, calls = _run_installer(tmp_path, curl_fail=True, skip_preflight=True)
    assert result.returncode == 0, result.stderr
    assert "preflight skipped" in result.stderr
    assert calls.count("pip check") == 1


def test_installer_fails_fast_when_pip_cannot_be_restored(tmp_path: Path) -> None:
    """No pip, no ensurepip and no network: say so once, do not loop four times."""
    result, calls = _run_installer(tmp_path, no_pip=True, ensurepip_fail=True, curl_fail=True)
    assert result.returncode != 0
    assert "could not be restored" in result.stderr
    assert "python3-venv" in result.stderr
    assert "after 4 attempts" not in result.stderr
    assert "pip install" not in calls


# ---------- shared safety guard (ai agent / ai linux) ----------


def _run_guard(
    tmp_path: Path, command: str, *extra: str, perms: dict | None = None
) -> subprocess.CompletedProcess:
    home = tmp_path / "home"
    (home / ".ai-cli").mkdir(parents=True)
    if perms is not None:
        (home / ".ai-cli" / "permissions.json").write_text(
            json.dumps(perms), encoding="utf-8"
        )
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["AI_AUDIT_FILE"] = str(tmp_path / "audit.jsonl")
    env["AI_CONFIG_FILE"] = str(tmp_path / "missing.json")
    return subprocess.run(
        [sys.executable, str(ROOT / "ai_helper.py"), "guard", command, *extra],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        start_new_session=True,  # no controlling TTY -> dangerous commands deny
        check=False,
    )


def _audit_actions(tmp_path: Path) -> list[str]:
    path = tmp_path / "audit.jsonl"
    if not path.exists():
        return []
    return [json.loads(line)["action"] for line in path.read_text(encoding="utf-8").splitlines()]


def test_guard_blocks_ungranted_path(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    perms = {"read": [], "write": [str(allowed)], "system": False}
    target = tmp_path / "not-allowed" / "x"
    result = _run_guard(tmp_path, f"rm -rf {target}", perms=perms)
    assert result.returncode == 3
    assert "not granted" in result.stderr
    assert "blocked" in _audit_actions(tmp_path)


def test_guard_allows_safe_command_and_audits(tmp_path: Path) -> None:
    result = _run_guard(tmp_path, "echo hello")
    assert result.returncode == 0, result.stderr
    assert "allow" in _audit_actions(tmp_path)


def test_guard_denies_dangerous_without_tty(tmp_path: Path) -> None:
    result = _run_guard(tmp_path, "rm -rf /")
    assert result.returncode == 3
    assert "not confirmed" in result.stderr
    assert "blocked" in _audit_actions(tmp_path)


def test_guard_yes_allows_dangerous(tmp_path: Path) -> None:
    result = _run_guard(tmp_path, "rm -rf /", "1", "agent")
    assert result.returncode == 0, result.stderr
    assert "allow" in _audit_actions(tmp_path)


def test_agents_use_shared_safety_guard() -> None:
    """Every shell loop that runs a model command must gate it first.

    This test exists because the guard was once missing from `run_agent` while
    `run_linux_agent` had it (issue #2). The original version of this test
    passed anyway: it read the first of two `run_agent` definitions. The
    duplicate is gone and `_function_block` now rejects ambiguity, but the
    real lesson is that a per-function check proves nothing about paths that
    are not listed here — so this list must name every loop.
    """
    text = (ROOT / "ai").read_text(encoding="utf-8")
    guarded_loops = (("run_agent", "agent"), ("run_linux_agent", "linux"))
    for function, source in guarded_loops:
        block = _function_block(text, function)
        assert f'guard "$cmd" "${{AUTO_YES:-0}}" {source}' in block, (
            f"{function} does not call the guard with source '{source}'"
        )
        assert 'audit-shell "$cmd"' in block, f"{function} does not audit the result"
        assert block.index("guard") < block.index("bash -c"), (
            f"{function} must check permissions before executing"
        )


def test_every_bash_c_in_ai_is_guarded() -> None:
    """No `bash -c "$cmd"` may appear outside a guarded loop.

    A structural backstop: if a new loop is added and someone forgets to list
    it in `test_agents_use_shared_safety_guard`, this still catches the raw
    execution site.
    """
    text = (ROOT / "ai").read_text(encoding="utf-8")
    unguarded = []
    for match in re.finditer(r'bash -c "\$cmd"', text):
        # Walk back to the enclosing function definition.
        prefix = text[: match.start()]
        enclosing = re.findall(r"^([a-zA-Z_][a-zA-Z0-9_]*)\(\) \{", prefix, re.MULTILINE)
        assert enclosing, "bash -c outside any function"
        name = enclosing[-1]
        block = _function_block(text, name)
        if 'guard "$cmd"' not in block:
            unguarded.append(name)
    assert not unguarded, (
        f"these functions run bash -c on a model command without the guard: {sorted(set(unguarded))}"
    )


def test_installer_exports_the_kb_index_path(tmp_path: Path) -> None:
    """`ai kb show` must find the index the installer wrote, not an empty default."""
    result, _calls = _run_installer(tmp_path, skip_preflight=True)
    assert result.returncode == 0, result.stderr
    env_sh = tmp_path / "prefix" / "lib" / "ai" / "env.sh"
    text = env_sh.read_text(encoding="utf-8")
    assert "AI_KB_PATH=" in text
    assert "prefix/lib/ai/help_index.json" in text


def test_installer_builds_the_help_index_with_a_real_python(tmp_path: Path) -> None:
    """A real interpreter builds the index during install, so the first run is warm."""
    result, _calls = _run_installer(tmp_path, real_venv=True)
    assert result.returncode == 0, result.stderr
    index = tmp_path / "prefix" / "lib" / "ai" / "help_index.json"
    assert index.is_file(), result.stdout
    data = json.loads(index.read_text(encoding="utf-8"))
    assert "df" in data and data["df"]["purpose"]
    assert re.search(r"Help index: \d+ commands", result.stdout)


def test_installer_stays_quiet_when_the_index_cannot_be_built(tmp_path: Path) -> None:
    """A stub interpreter that prints nothing must not break the install."""
    result, _calls = _run_installer(tmp_path, skip_preflight=True)
    assert result.returncode == 0, result.stderr
    assert "Help index: not built" in result.stdout
