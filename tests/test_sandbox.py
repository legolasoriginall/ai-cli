"""Sandbox policy, backend selection and execution-path tests.

These pin the contract `SECURITY.md` asked for: model commands can run
under an OS-level sandbox (bwrap / systemd-run / rlimit) instead of relying
only on the static permission gate. Backends that cannot run in the test
environment fail loudly when explicitly requested and degrade honestly
under `auto`.
"""

from pathlib import Path

import pytest

import sandbox as sb


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_SANDBOX", raising=False)
    monkeypatch.delenv("AI_SANDBOX_NETWORK", raising=False)
    sb._clear_probe_cache()


def test_policy_from_env_on_by_default() -> None:
    # Sandboxing is on by default for model commands; AI_SANDBOX=off is the
    # explicit escape hatch.
    policy = sb.policy_from_env()
    assert policy.enabled is True
    assert policy.backend == "auto"
    assert policy.network is False


def test_policy_from_env_off_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_SANDBOX", "off")
    policy = sb.policy_from_env()
    assert policy.enabled is False
    assert policy.backend == "off"


def test_policy_from_env_auto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_SANDBOX", "auto")
    policy = sb.policy_from_env()
    assert policy.enabled is True
    assert policy.backend == "auto"
    assert policy.network is False


def test_policy_from_env_network_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_SANDBOX", "auto")
    monkeypatch.setenv("AI_SANDBOX_NETWORK", "1")
    assert sb.policy_from_env().network is True


def test_policy_from_env_unknown_value_is_auto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_SANDBOX", "banana")
    assert sb.policy_from_env().backend == "auto"


def test_trusted_policy_never_sandboxes() -> None:
    policy = sb.SandboxPolicy(enabled=True, backend="auto", trusted=True)
    backend, _note = sb._select_backend(policy)
    assert backend == "none"


def test_explicit_bwrap_unavailable_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "_probe_bwrap", lambda: False)
    policy = sb.SandboxPolicy(enabled=True, backend="bwrap")
    with pytest.raises(sb.SandboxUnavailable):
        sb._select_backend(policy)


def test_explicit_systemd_unavailable_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "_probe_systemd", lambda: False)
    policy = sb.SandboxPolicy(enabled=True, backend="systemd")
    with pytest.raises(sb.SandboxUnavailable):
        sb._select_backend(policy)


def test_auto_degrades_to_rlimit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "_probe_bwrap", lambda: False)
    monkeypatch.setattr(sb, "_probe_systemd", lambda: False)
    backend, note = sb._select_backend(sb.SandboxPolicy(enabled=True, backend="auto"))
    assert backend == "rlimit"
    assert "no filesystem isolation" in note


def test_auto_prefers_bwrap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sb, "_probe_bwrap", lambda: True)
    monkeypatch.setattr(sb, "_probe_systemd", lambda: True)
    backend, _note = sb._select_backend(sb.SandboxPolicy(enabled=True, backend="auto"))
    assert backend == "bwrap"


def test_bwrap_argv_isolates_and_binds_only_grants(tmp_path: Path) -> None:
    policy = sb.SandboxPolicy(
        enabled=True, backend="bwrap", network=False,
        read_paths=("/etc/hostname",), write_paths=(str(tmp_path / "out"),),
    )
    argv = sb._bwrap_argv(policy, "echo hi", tmp_path)
    joined = " ".join(argv)
    assert "--unshare-all" in argv
    assert "--unshare-net" in argv
    assert "--die-with-parent" in argv
    assert "--ro-bind /etc/hostname /etc/hostname" in joined
    assert f"--bind {tmp_path} {tmp_path}" in joined
    assert "/bin/sh" in argv and "echo hi" in argv


def test_bwrap_argv_network_opt_in(tmp_path: Path) -> None:
    policy = sb.SandboxPolicy(enabled=True, backend="bwrap", network=True)
    argv = sb._bwrap_argv(policy, "true", tmp_path)
    assert "--unshare-net" not in argv


def test_systemd_argv_caps_resources(tmp_path: Path) -> None:
    policy = sb.SandboxPolicy(enabled=True, backend="systemd", memory_mb=256, max_processes=32)
    argv = sb._systemd_argv(policy, "echo hi", tmp_path)
    joined = " ".join(argv)
    assert "DynamicUser=yes" in joined
    assert "MemoryMax=256M" in joined
    assert "TasksMax=32" in joined
    assert "ProtectSystem=strict" in joined
    assert f"ReadWritePaths={tmp_path}" in joined


def test_safe_env_scrubs_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_API_KEY", "hunter2")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "shh")
    monkeypatch.setenv("HARMLESS_FLAG", "1")
    env = sb._safe_env(None)
    assert "MY_API_KEY" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert "PATH" in env


def test_safe_env_keeps_ai_flags() -> None:
    env = sb._safe_env({"AI_SANDBOX": "auto", "PATH": "/bin", "OPENAI_API_KEY": "x"})
    assert env["AI_SANDBOX"] == "auto"
    assert "OPENAI_API_KEY" not in env


def test_safe_env_allowlist_wins_over_secret_heuristic() -> None:
    # SSH_AUTH_SOCK / XAUTHORITY contain "auth" but are explicitly
    # allowlisted: commands must keep working ssh-agent / X11 access.
    env = sb._safe_env({
        "SSH_AUTH_SOCK": "/run/user/1000/agent.sock",
        "XAUTHORITY": "/home/u/.Xauthority",
        "PATH": "/bin",
    })
    assert env["SSH_AUTH_SOCK"] == "/run/user/1000/agent.sock"
    assert env["XAUTHORITY"] == "/home/u/.Xauthority"


def test_rlimit_run_executes_and_limits(tmp_path: Path) -> None:
    policy = sb.SandboxPolicy(enabled=True, backend="rlimit", memory_mb=512)
    result = sb.run_sandboxed("echo SANDBOX_OK", policy, timeout=10, cwd=str(tmp_path))
    assert result.returncode == 0
    assert "SANDBOX_OK" in result.stdout


def test_rlimit_run_scrubs_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEAKED_SECRET_TOKEN", "should-not-leak")
    policy = sb.SandboxPolicy(enabled=True, backend="rlimit")
    result = sb.run_sandboxed("echo ${LEAKED_SECRET_TOKEN:-EMPTY}", policy, timeout=10, cwd=str(tmp_path))
    assert "EMPTY" in result.stdout


def test_run_command_with_sandbox_policy(tmp_path: Path) -> None:
    import autopilot as ap

    policy = sb.SandboxPolicy(enabled=True, backend="rlimit")
    out, code = ap.run_command("echo VIA_AUTOPILOT", timeout=10, cwd=str(tmp_path), sandbox=policy)
    assert code == 0
    assert "VIA_AUTOPILOT" in out


def test_run_autopilot_accepts_sandbox() -> None:
    import inspect

    import autopilot

    params = inspect.signature(autopilot.run_autopilot).parameters
    assert "sandbox" in params


def test_describe_backend_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_SANDBOX", "off")
    assert sb.describe_backend().startswith("sandbox: off")


def test_describe_backend_on_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_SANDBOX", raising=False)
    assert sb.describe_backend().startswith("sandbox: ")


def test_bwrap_probe_honest() -> None:
    # Whatever this machine reports, the probe must return a plain bool and
    # never raise — backend selection depends on it.
    assert isinstance(sb._probe_bwrap(), bool)
    assert isinstance(sb._probe_systemd(), bool)


def test_auto_backend_executes(tmp_path: Path) -> None:
    # End-to-end on whatever backend `auto` picks on this machine: the
    # command must run and produce output (weaker backends still execute).
    policy = sb.SandboxPolicy(enabled=True, backend="auto")
    result = sb.run_sandboxed("echo AUTO_OK", policy, timeout=15, cwd=str(tmp_path))
    assert result.returncode == 0
    assert "AUTO_OK" in result.stdout


def test_granted_paths_merged_into_prepared_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # prepare_sandbox must merge permissions.list_permissions() grants so
    # the bwrap binds mirror exactly what the static gate allows.
    import permissions as perms

    granted_read = tmp_path / "shared"
    granted_read.mkdir()
    granted_write = tmp_path / "out"
    granted_write.mkdir()
    monkeypatch.setattr(
        perms, "list_permissions",
        lambda: {
            str(granted_read): {"read": True, "write": False},
            str(granted_write): {"read": True, "write": True},
            "system": False,
        },
    )
    policy = sb.SandboxPolicy(enabled=True, backend="rlimit")
    prepared = sb.prepare_sandbox(policy, tmp_path)
    assert str(granted_read) in prepared.policy.read_paths
    assert str(granted_write) in prepared.policy.write_paths


def test_bwrap_argv_binds_granted_paths(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    policy = sb.SandboxPolicy(
        enabled=True, backend="bwrap",
        read_paths=("/etc/hostname",), write_paths=(str(tmp_path / "out"),),
    )
    argv = sb._bwrap_argv(policy, "echo hi", tmp_path)
    joined = " ".join(argv)
    assert "--ro-bind /etc/hostname /etc/hostname" in joined
    assert f"--bind {tmp_path / 'out'} {tmp_path / 'out'}" in joined


def test_run_argv_sandboxed_executes_without_shell(tmp_path: Path) -> None:
    # Plugins are argv-shaped: arguments with spaces/metacharacters must
    # survive intact (no shlex.join round-trip through a shell).
    policy = sb.SandboxPolicy(enabled=True, backend="rlimit")
    result = sb.run_argv_sandboxed(
        ["python3", "-c", "import sys; print(sys.argv[1])", "a b; rm -rf /"],
        policy, timeout=15, cwd=str(tmp_path),
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "a b; rm -rf /"


def test_plugin_runs_sandboxed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # SEC-07: run_plugin must go through the sandbox (rlimit here) and
    # still execute the plugin with its arguments.
    import plugins as plug

    tool = tmp_path / "hello"
    tool.write_text("#!/bin/sh\necho PLUGIN_OK \"$1\"\n", encoding="utf-8")
    tool.chmod(0o755)
    monkeypatch.setattr(plug, "PLUGIN_DIR", tmp_path)
    policy = sb.SandboxPolicy(enabled=True, backend="rlimit")
    out, code = plug.run_plugin("hello", ["world"], sandbox=policy)
    assert code == 0
    assert "PLUGIN_OK world" in out


def test_popen_sandboxed_rlimit(tmp_path: Path) -> None:
    policy = sb.SandboxPolicy(enabled=True, backend="rlimit")
    proc = sb.popen_sandboxed("echo BG_OK", policy, stdout=None, stderr=None, cwd=str(tmp_path))
    out, _err = proc.communicate(timeout=10)
    assert proc.returncode == 0


def test_popen_sandboxed_applies_rlimits(tmp_path: Path) -> None:
    # Regression: the background-job path had no preexec, so `tool_bg` was
    # the one execution path running without any resource cap.
    import subprocess

    policy = sb.SandboxPolicy(enabled=True, backend="rlimit", memory_mb=512)
    proc = sb.popen_sandboxed(
        'python3 -c "import resource;print(resource.getrlimit(resource.RLIMIT_AS)[0])"',
        policy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(tmp_path),
    )
    out, err = proc.communicate(timeout=20)
    assert proc.returncode == 0, err
    assert out is not None and out.strip() == str(512 * 1024 * 1024)


def test_systemd_argv_marks_granted_reads_read_only(tmp_path: Path) -> None:
    # ProtectHome HIDES /home entirely: ReadOnlyPaths is what re-exposes a
    # granted read path under systemd, exactly like --ro-bind does for bwrap.
    granted = tmp_path / "docs"
    granted.mkdir()
    policy = sb.SandboxPolicy(enabled=True, backend="systemd", read_paths=(str(granted),))
    joined = " ".join(sb._systemd_argv(policy, "echo hi", tmp_path))
    assert f"ReadOnlyPaths={granted}" in joined


def test_systemd_argv_write_grants_stay_writable(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    policy = sb.SandboxPolicy(
        enabled=True, backend="systemd",
        read_paths=(str(out_dir),), write_paths=(str(out_dir),),
    )
    joined = " ".join(sb._systemd_argv(policy, "echo hi", tmp_path))
    assert f"ReadWritePaths={out_dir}" in joined
    # A writable grant must never be demoted to read-only.
    assert f"ReadOnlyPaths={out_dir}" not in joined


def test_systemd_argv_skips_vanished_read_grants(tmp_path: Path) -> None:
    # systemd fails the whole unit for a missing path: a grant that vanished
    # between the permissions file and the run must not break execution.
    ghost = tmp_path / "ghost"
    policy = sb.SandboxPolicy(enabled=True, backend="systemd", read_paths=(str(ghost),))
    joined = " ".join(sb._systemd_argv(policy, "echo hi", tmp_path))
    assert "ReadOnlyPaths=" not in joined
