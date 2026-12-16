"""OS-level sandbox for model-proposed shell commands.

The permission gate (`permissions.check_command`) and the dangerous-command
matcher are static heuristics: they cannot follow `cd`, scripts, or a
program that writes files internally. This module adds the hard boundary
`SECURITY.md` asked for — the command runs in a restricted environment:

  1. **bubblewrap** (`bwrap`) when available and usable: private mount/pid/
     ipc/uts namespaces, read-only system dirs, the working directory and
     granted write paths bind-mounted writable, everything else (including
     the real `$HOME`) hidden, network off unless requested, `--die-with-parent`.
  2. **systemd-run** when available: `DynamicUser`, `PrivateTmp`,
     `ProtectSystem=strict`, `ReadWritePaths`, memory/CPU/tasks caps.
  3. **rlimit fallback**: same process, but CPU/memory/file-size/process
     limits plus a scrubbed environment. Weaker (no filesystem isolation),
     and reported honestly as such.

Backend selection is by probe (a real throwaway run), never by mere
presence on PATH — a `bwrap` binary that cannot create namespaces must not
be trusted. `AI_SANDBOX=off|auto|bwrap|systemd|rlimit` picks a backend;
`auto` (the default when sandboxing is on) tries them in order.

Sandboxing is **on by default** for model-proposed commands: with
``AI_SANDBOX`` unset the policy is ``auto`` (strongest backend that works,
degrading to rlimit). ``AI_SANDBOX=off`` (or ``--no-sandbox``) turns it off;
``auto|bwrap|systemd|rlimit`` pick a backend explicitly. Trusted,
user-authored commands (lifecycle hooks) pass an explicit off policy and
skip the sandbox entirely — they are the user's own configuration, not
model output. Granted paths from ``permissions.list_permissions()`` are
merged into the policy at prepare time, so the sandbox sees exactly what
the static gate allows.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

Backend = Literal["bwrap", "systemd", "rlimit", "none"]

# Environment variables that must never leak into a sandboxed command:
# credentials and tokens the model has no business reading.
_SECRET_ENV_RE = re.compile(
    r"(?i)(secret|token|api[_-]?key|password|passwd|credential|private[_-]?key|"
    r"access[_-]?key|auth|cookie|session)"
)
# Variables a command needs to function at all.
_ENV_ALLOWLIST = {
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "LANG", "LANGUAGE",
    "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "PWD", "OLDPWD", "EDITOR",
    "VISUAL", "PAGER", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
    "SSH_AUTH_SOCK", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
    "COLORTERM", "LINES", "COLUMNS", "HOSTNAME",
}
# Always read-only system directories (binaries, libs, config, devices).
_SYSTEM_RO = ("/usr", "/etc", "/bin", "/sbin", "/lib", "/lib64", "/opt", "/var")
_DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom", "/dev/tty")

# Probe results are cached: probing spawns a process, and run_command is hot.
_probe_cache: dict[str, bool] = {}


class SandboxUnavailable(RuntimeError):
    """The requested sandbox backend cannot run on this machine."""


@dataclass(frozen=True)
class SandboxPolicy:
    """What a sandboxed command may touch and consume."""

    enabled: bool = False
    backend: str = "auto"  # auto | bwrap | systemd | rlimit | off
    network: bool = False
    read_paths: tuple[str, ...] = ()
    write_paths: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    cpu_seconds: int = 0  # 0 = no explicit cap beyond the wall-clock timeout
    memory_mb: int = 2048
    max_processes: int = 256
    max_file_mb: int = 512
    trusted: bool = False  # user-authored command: skip sandboxing entirely


@dataclass
class PreparedSandbox:
    """A policy resolved against a concrete working directory."""

    policy: SandboxPolicy
    backend: Backend
    cwd: Path
    home: Path | None = None  # scratch HOME for bwrap (tmpfs inside)
    note: str = ""


def _resolved(path: str | Path) -> str:
    return str(Path(path).expanduser().resolve())


def _safe_env(base: dict[str, str] | None) -> dict[str, str]:
    """Allowlisted environment with secrets scrubbed.

    Starts from ``base`` (or the current environment), keeps only known-safe
    variables plus ``AI_*`` flags the child may need, and drops anything
    whose name looks like a credential.
    """
    source = dict(os.environ) if base is None else dict(base)
    out: dict[str, str] = {}
    for key, value in source.items():
        # Allowlisted variables pass even when their name merely *contains*
        # a credential-looking substring (SSH_AUTH_SOCK, XAUTHORITY): the
        # allowlist is explicit and safe, so it wins over the heuristic.
        if key in _ENV_ALLOWLIST:
            out[key] = value
        elif _SECRET_ENV_RE.search(key):
            continue
        elif key.startswith("AI_"):
            out[key] = value
    out.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    return out


def _apply_limits(policy: SandboxPolicy) -> None:
    """Apply rlimits in the child (preexec). Best-effort per limit."""
    import resource

    def _set(kind: int, value: int) -> None:
        if value <= 0:
            return
        try:
            soft, hard = resource.getrlimit(kind)
            if hard != resource.RLIM_INFINITY:
                value = min(value, hard)
            resource.setrlimit(kind, (value, hard))
        except (ValueError, OSError):
            pass

    _set(resource.RLIMIT_CPU, policy.cpu_seconds)
    _set(resource.RLIMIT_AS, policy.memory_mb * 1024 * 1024)
    _set(resource.RLIMIT_NPROC, policy.max_processes)
    _set(resource.RLIMIT_FSIZE, policy.max_file_mb * 1024 * 1024)
    _set(resource.RLIMIT_NOFILE, 256)


def _rlimit_value(name: str, value: int) -> tuple[int, int]:
    import resource

    kinds = {
        "cpu": resource.RLIMIT_CPU,
        "as": resource.RLIMIT_AS,
        "nproc": resource.RLIMIT_NPROC,
        "fsize": resource.RLIMIT_FSIZE,
        "nofile": resource.RLIMIT_NOFILE,
    }
    kind = kinds[name]
    soft, hard = resource.getrlimit(kind)
    if value <= 0:
        return soft, hard
    if hard != resource.RLIM_INFINITY:
        value = min(value, hard)
    return value, hard


def _systemd_memory(value_mb: int) -> str:
    return f"{value_mb}M"


def _systemd_cpu(value: int) -> str:
    return f"{value}s" if value > 0 else "infinity"


def _bwrap_argv(policy: SandboxPolicy, command: str, cwd: Path) -> list[str]:
    """bubblewrap argv: fresh namespaces, ro system, rw only where granted."""
    argv = [
        "bwrap",
        "--die-with-parent",
        "--unshare-all",
        "--proc", "/proc",
        "--dev", "/dev",
    ]
    if not policy.network:
        argv.append("--unshare-net")
    for dev in _DEVICES:
        argv += ["--dev-bind", dev, dev]
    for sysdir in _SYSTEM_RO:
        if Path(sysdir).exists():
            argv += ["--ro-bind", sysdir, sysdir]
    # Private scratch HOME and /tmp: writes never reach the real ones.
    argv += ["--tmpfs", "/tmp"]
    argv += ["--tmpfs", str(Path.home())]
    # Read-only views of granted read paths and the working tree.
    seen: set[str] = set()
    for raw in policy.read_paths:
        target = _resolved(raw)
        if target not in seen and Path(target).exists():
            seen.add(target)
            argv += ["--ro-bind", target, target]
    # The working directory is where the agent does its job: writable.
    argv += ["--bind", str(cwd), str(cwd)]
    for raw in policy.write_paths:
        target = _resolved(raw)
        if target == str(cwd) or target in seen:
            continue
        seen.add(target)
        if Path(target).exists():
            argv += ["--bind", target, target]
    argv += ["--chdir", str(cwd), "--", "/bin/sh", "-c", command]
    return argv


def _systemd_argv(policy: SandboxPolicy, command: str, cwd: Path) -> list[str]:
    """systemd-run argv: DynamicUser + ProtectSystem + explicit rw paths."""
    argv = [
        "systemd-run", "--quiet", "--wait", "--collect",
        "--property=DynamicUser=yes",
        "--property=PrivateTmp=yes",
        "--property=ProtectSystem=strict",
        "--property=ProtectHome=yes",
        "--property=NoNewPrivileges=yes",
        "--property=MemoryMax=" + _systemd_memory(policy.memory_mb),
        "--property=CPUQuota=" + _systemd_cpu(policy.cpu_seconds),
        "--property=TasksMax=" + str(policy.max_processes),
        "--property=LimitFSIZE=" + str(policy.max_file_mb * 1024 * 1024),
    ]
    if not policy.network:
        argv.append("--property=PrivateNetwork=yes")
    rw = list(dict.fromkeys([str(cwd)] + [_resolved(p) for p in policy.write_paths]))
    for path in rw:
        argv.append(f"--property=ReadWritePaths={path}")
    # Granted read paths become explicitly read-only. ProtectSystem=strict
    # already keeps the tree read-only, but ProtectHome HIDES /home entirely;
    # ReadOnlyPaths re-exposes exactly the grants the static gate allows and
    # nothing else. Existing paths only — a vanished grant must not fail the
    # whole unit — and never for a path that is already writable.
    seen = set(rw)
    for raw in policy.read_paths:
        target = _resolved(raw)
        if target in seen or not Path(target).exists():
            continue
        seen.add(target)
        argv.append(f"--property=ReadOnlyPaths={target}")
    argv += ["--working-directory", str(cwd), "--", "/bin/sh", "-c", command]
    return argv


def _probe_bwrap() -> bool:
    """True only if bwrap can actually create namespaces here."""
    if "bwrap" in _probe_cache:
        return _probe_cache["bwrap"]
    ok = False
    if shutil.which("bwrap"):
        try:
            proc = subprocess.run(
                ["bwrap", "--die-with-parent", "--unshare-all", "--proc", "/proc",
                 "--dev", "/dev", "--ro-bind", "/usr", "/usr", "/bin/true"],
                capture_output=True, timeout=10,
            )
            ok = proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
    _probe_cache["bwrap"] = ok
    return ok


def _probe_systemd() -> bool:
    """True only if systemd-run can start a scoped unit here."""
    if "systemd" in _probe_cache:
        return _probe_cache["systemd"]
    ok = False
    if shutil.which("systemd-run"):
        try:
            proc = subprocess.run(
                ["systemd-run", "--quiet", "--wait", "--collect",
                 "--property=DynamicUser=yes", "/bin/true"],
                capture_output=True, timeout=15,
            )
            ok = proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
    _probe_cache["systemd"] = ok
    return ok


def _requested_backend() -> str:
    raw = (os.environ.get("AI_SANDBOX") or "").strip().lower()
    if raw in ("off", "0", "false", "no"):
        return "off"
    return raw if raw in ("auto", "bwrap", "systemd", "rlimit") else "auto"


def _clear_probe_cache() -> None:
    _probe_cache.clear()


def _select_backend(policy: SandboxPolicy) -> tuple[Backend, str]:
    """Resolve (backend, note). Explicit requests fail loudly, auto degrades."""
    if policy.trusted or not policy.enabled or policy.backend == "off":
        return "none", "sandbox disabled (trusted command or switched off)"
    want = policy.backend
    if want == "bwrap":
        if _probe_bwrap():
            return "bwrap", "bubblewrap namespaces"
        raise SandboxUnavailable("AI_SANDBOX=bwrap but bwrap cannot run here")
    if want == "systemd":
        if _probe_systemd():
            return "systemd", "systemd-run DynamicUser unit"
        raise SandboxUnavailable("AI_SANDBOX=systemd but systemd-run cannot run here")
    if want == "rlimit":
        return "rlimit", "rlimit fallback (no filesystem isolation)"
    # auto: strongest available.
    if _probe_bwrap():
        return "bwrap", "bubblewrap namespaces"
    if _probe_systemd():
        return "systemd", "systemd-run DynamicUser unit"
    return "rlimit", "rlimit fallback (no filesystem isolation)"


def _granted_paths() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Granted read/write paths from the permissions store (best-effort).

    The sandbox must see exactly what the static gate allows, so the
    explicit grants in ``permissions.list_permissions()`` are merged into
    every policy at prepare time. Any failure (no permissions module, no
    file, corrupt data) yields empty tuples — the sandbox then binds only
    the working directory, which is the safe direction.
    """
    try:
        import permissions as _perms

        listing = _perms.list_permissions()
    except Exception:  # noqa: BLE001 - sandboxing must never crash on grants
        return (), ()
    read_paths: list[str] = []
    write_paths: list[str] = []
    for path, flags in listing.items():
        if path == "system" or not isinstance(flags, dict):
            continue
        if flags.get("read"):
            read_paths.append(path)
        if flags.get("write"):
            write_paths.append(path)
    return tuple(read_paths), tuple(write_paths)


def _with_grants(policy: SandboxPolicy) -> SandboxPolicy:
    """Return ``policy`` with permission grants merged in (deduplicated)."""
    read_grants, write_grants = _granted_paths()
    if not read_grants and not write_grants:
        return policy
    merged_read = tuple(dict.fromkeys((*policy.read_paths, *read_grants)))
    merged_write = tuple(dict.fromkeys((*policy.write_paths, *write_grants)))
    if merged_read == policy.read_paths and merged_write == policy.write_paths:
        return policy
    return SandboxPolicy(
        enabled=policy.enabled,
        backend=policy.backend,
        network=policy.network,
        read_paths=merged_read,
        write_paths=merged_write,
        env=policy.env,
        cpu_seconds=policy.cpu_seconds,
        memory_mb=policy.memory_mb,
        max_processes=policy.max_processes,
        max_file_mb=policy.max_file_mb,
        trusted=policy.trusted,
    )


def prepare_sandbox(policy: SandboxPolicy, cwd: Path | None) -> PreparedSandbox:
    """Resolve a policy against a working directory (no process spawned).

    Permission grants are merged in here so every execution path
    (``run_sandboxed``, ``popen_sandboxed``, ``run_argv_sandboxed``) sees
    the same view the static gate enforces.
    """
    workdir = (cwd or Path.cwd()).expanduser().resolve()
    effective = _with_grants(policy)
    backend, note = _select_backend(effective)
    return PreparedSandbox(policy=effective, backend=backend, cwd=workdir, note=note)


def build_argv(prepared: PreparedSandbox, command: str) -> list[str]:
    """Full argv for a prepared sandbox (shell command included)."""
    if prepared.backend == "bwrap":
        return _bwrap_argv(prepared.policy, command, prepared.cwd)
    if prepared.backend == "systemd":
        return _systemd_argv(prepared.policy, command, prepared.cwd)
    return ["/bin/sh", "-c", command]


def build_run_argv(prepared: PreparedSandbox, argv: list[str]) -> list[str]:
    """Full argv for a prepared sandbox running a ready argv (no shell)."""
    if prepared.backend == "bwrap":
        return _bwrap_argv(prepared.policy, "", prepared.cwd)[:-3] + list(argv)
    if prepared.backend == "systemd":
        return _systemd_argv(prepared.policy, "", prepared.cwd)[:-3] + list(argv)
    return list(argv)


def _kill_group(proc: subprocess.Popen[str]) -> None:
    """Kill the whole process group so grandchildren cannot outlive timeout."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def run_sandboxed(
    command: str,
    policy: SandboxPolicy,
    timeout: int,
    env: dict[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``command`` under ``policy`` and return the completed process.

    Raises SandboxUnavailable when an explicitly requested backend cannot
    run; ``auto`` degrades to the strongest backend that works.
    """
    workdir = Path(cwd).expanduser().resolve() if cwd else Path.cwd()
    prepared = prepare_sandbox(policy, workdir)
    argv = build_argv(prepared, command)
    run_env = _safe_env(env)
    run_env.update(policy.env)
    if prepared.backend == "rlimit":
        return subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout,
            env=run_env, cwd=str(workdir), preexec_fn=lambda: _apply_limits(policy),
        )
    return subprocess.run(
        argv, capture_output=True, text=True, timeout=timeout,
        env=run_env, cwd=str(workdir), start_new_session=True,
    )


def popen_sandboxed(
    command: str,
    policy: SandboxPolicy,
    stdout: Any,
    stderr: Any,
    cwd: str | os.PathLike[str] | None = None,
) -> subprocess.Popen[str]:
    """Popen variant for background jobs (argv form, no shell quoting issues)."""
    workdir = Path(cwd).expanduser().resolve() if cwd else Path.cwd()
    prepared = prepare_sandbox(policy, workdir)
    argv = build_argv(prepared, command)
    if prepared.backend == "rlimit":
        # Background jobs must carry the same caps as synchronous runs:
        # without this, `tool_bg` was the one path running uncapped.
        return subprocess.Popen(
            argv, stdout=stdout, stderr=stderr, cwd=str(workdir),
            env=_safe_env(None), start_new_session=True, text=True,
            preexec_fn=lambda: _apply_limits(prepared.policy),
        )
    return subprocess.Popen(
        argv, stdout=stdout, stderr=stderr, cwd=str(workdir),
        env=_safe_env(None), start_new_session=True, text=True,
    )


def run_argv_sandboxed(
    argv: list[str],
    policy: SandboxPolicy,
    timeout: int,
    env: dict[str, str] | None = None,
    cwd: str | os.PathLike[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a ready argv (no shell) under ``policy``.

    Plugins are argv-shaped already; routing them through here keeps their
    arguments intact (no ``shlex.join`` round-trip through a shell) while
    still getting the namespace/rlimit boundary.
    """
    workdir = Path(cwd).expanduser().resolve() if cwd else Path.cwd()
    prepared = prepare_sandbox(policy, workdir)
    full_argv = build_run_argv(prepared, argv)
    run_env = _safe_env(env)
    run_env.update(prepared.policy.env)
    if prepared.backend == "rlimit":
        return subprocess.run(
            full_argv, capture_output=True, text=True, timeout=timeout,
            env=run_env, cwd=str(workdir),
            preexec_fn=lambda: _apply_limits(prepared.policy),
        )
    return subprocess.run(
        full_argv, capture_output=True, text=True, timeout=timeout,
        env=run_env, cwd=str(workdir), start_new_session=True,
    )


def policy_from_env() -> SandboxPolicy:
    """Default policy from ``AI_SANDBOX`` (on unless explicitly disabled).

    Unset/unknown values mean ``auto``: the strongest backend that works
    on this machine, degrading to rlimit. ``off`` (or ``0/false/no``)
    disables sandboxing entirely — the escape hatch for environments
    where even rlimit is too weak a fit.
    """
    raw = os.environ.get("AI_SANDBOX", "").strip().lower()
    if raw in ("off", "0", "false", "no"):
        return SandboxPolicy(enabled=False, backend="off")
    backend = raw if raw in ("auto", "bwrap", "systemd", "rlimit") else "auto"
    network = os.environ.get("AI_SANDBOX_NETWORK", "").strip().lower() in ("1", "true", "yes", "on")
    return SandboxPolicy(enabled=True, backend=backend, network=network)


def sandbox_enabled() -> bool:
    return policy_from_env().enabled


def describe_backend() -> str:
    """Human-readable one-liner for `--help` / status output."""
    policy = policy_from_env()
    if not policy.enabled:
        # Sandbox is on by default now: seeing "off" means it was turned off.
        return "sandbox: off (AI_SANDBOX=off is set — unset it to re-enable)"
    try:
        backend, note = _select_backend(policy)
    except SandboxUnavailable as exc:
        return f"sandbox: unavailable ({exc})"
    return f"sandbox: {backend} ({note})"
