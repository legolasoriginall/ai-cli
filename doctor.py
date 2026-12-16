"""Health diagnostics for ai-cli (inspired by `alphacode doctor`)."""

import importlib
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

from ai_client import health, is_ready, is_running, server_url

REQUIRED_MODULES = [
    "torch", "transformers", "huggingface_hub", "numpy",
    "regex", "tokenizers", "safetensors",
]

# Only these modules are needed to actually run a model.
REQUIRED_FOR_RUN = {"torch", "transformers", "huggingface_hub", "tokenizers", "safetensors"}

# ai-cli's own modules that must import for the tool to work at all.
CORE_MODULES = [
    "ai_engine", "ai_helper", "ai_config", "ai_utils", "ai_client",
    "permissions", "audit", "skills", "pentest",
]

# Paths the launcher and runtime actually consult.
DEFAULT_PATHS = [
    os.path.expanduser("~/.ai-cli.json"),
    os.path.expanduser("~/.ai-cli/permissions.json"),
    os.path.expanduser("~/.local/share/ai-cli/help_index.json"),
    os.path.expanduser("~/.cache/ai-cli/free-ai-providers.json"),
]


def check_modules() -> dict[str, Any]:
    result = {}
    for name in REQUIRED_MODULES:
        try:
            module = importlib.import_module(name)
            version = getattr(module, "__version__", "unknown")
            result[name] = {"ok": True, "version": version, "required": name in REQUIRED_FOR_RUN}
        except Exception as exc:  # noqa: BLE001
            result[name] = {
                "ok": False,
                "error": str(exc),
                "required": name in REQUIRED_FOR_RUN,
            }
    return result


def check_python() -> dict[str, Any]:
    # pyproject.toml requires >=3.11; reporting 3.10 as healthy made doctor
    # disagree with the installer and with `pip install`.
    return {
        "version": platform.python_version(),
        "executable": sys.executable,
        "ok": sys.version_info >= (3, 11),
        "required": "3.11+",
    }


def check_server() -> dict[str, Any]:
    running = is_running()
    data = {"running": running, "ready": False, "url": server_url()}
    if running:
        payload = health() or {}
        data["ready"] = is_ready()
        data["health"] = payload
        if payload.get("model"):
            data["model"] = payload["model"]
    return data


def check_install() -> dict[str, Any]:
    """Report where the launcher and modules actually live now."""
    import ai_engine

    lib = Path(ai_engine.__file__).resolve().parent
    launcher = shutil.which("ai")
    return {
        "launcher": launcher or "not on PATH (run ./ai or add the install dir to PATH)",
        "lib_dir": str(lib),
        "config": os.path.expanduser(os.environ.get("AI_CONFIG_FILE", "~/.ai-cli.json")),
        "python": sys.executable,
    }


def check_sandbox() -> dict[str, Any]:
    """Report the OS sandbox that wraps model-generated commands.

    `describe_backend()` probes the backends (bwrap/systemd-run) and reports
    what would actually run here, so this section answers "is the sandbox
    really on, and under which backend?" without reading the source.
    """
    try:
        import sandbox

        policy = sandbox.policy_from_env()
        return {
            "enabled": policy.enabled,
            "requested": policy.backend,
            "network": policy.network,
            "status": sandbox.describe_backend(),
        }
    except Exception as exc:  # noqa: BLE001 - diagnostics must never crash
        return {"enabled": False, "requested": "?", "network": False,
                "status": f"sandbox: unavailable ({exc})"}


def check_disk(paths: list[str]) -> dict[str, Any]:
    out: dict[str, dict[str, object]] = {}
    for path in paths:
        p = Path(path).expanduser()
        if p.exists():
            try:
                out[str(p)] = {"exists": True, "size_bytes": p.stat().st_size}
            except OSError:
                out[str(p)] = {"exists": True, "error": "stat failed"}
        else:
            out[str(p)] = {"exists": False}
    return out


def check_tools() -> dict[str, Any]:
    names = ["bash", "curl", "git", "python3", "fzf", "jq", "opencode"]
    return {name: shutil.which(name) for name in names}


def check_core_modules() -> dict[str, Any]:
    """Import ai-cli's own modules and report which are loadable.

    A module that fails to import means the corresponding `ai` subcommand is
    broken at runtime, even when every heavy dependency is present.
    """
    result: dict[str, dict[str, object]] = {}
    for name in CORE_MODULES:
        try:
            importlib.import_module(name)
            result[name] = {"ok": True}
        except Exception as exc:  # noqa: BLE001
            result[name] = {"ok": False, "error": str(exc)}
    return result


def check_paths(paths: list[str] | None = None) -> dict[str, Any]:
    """Report whether the config/data paths the runtime reads actually exist."""
    out: dict[str, dict[str, object]] = {}
    for path in paths or DEFAULT_PATHS:
        p = Path(path)
        try:
            out[str(p)] = {"exists": p.exists()}
        except OSError:
            out[str(p)] = {"exists": False, "error": "stat failed"}
    return out


def check_knowledge() -> dict[str, Any]:
    """Report the offline knowledge that makes answers specific.

    An empty help index or an empty skills directory is silent at runtime: the
    model simply answers from memory. Surfacing it here turns "the tool feels
    vague" into an actionable line.
    """
    import linux_kb

    path = os.path.expanduser(
        os.environ.get("AI_KB_PATH", "~/.local/share/ai-cli/help_index.json")
    )
    index = linux_kb.load_help_index(path)
    installed, _total = linux_kb.index_counts(index)
    info = {
        "index_path": path,
        "indexed": len(index),
        "installed": installed,
        "catalogue": linux_kb.command_count(),
    }
    try:
        import skills

        info["skills"] = len(skills.discover())
    except Exception:  # noqa: BLE001
        info["skills"] = None
    try:
        import linux_guides

        info["guides"] = len(linux_guides.GUIDES)
    except Exception:  # noqa: BLE001
        info["guides"] = None
    return info


def _ram_gb() -> float | None:
    """Total RAM in GB, from /proc where it exists and sysconf elsewhere.

    The /proc-only version printed "? GB RAM" on macOS and any BSD, which made
    the hardware line look broken exactly where the tool is also supported.
    """
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 1024 / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3, 1)
    except (AttributeError, OSError, ValueError):
        return None


def check_hardware() -> dict[str, Any]:
    info: dict[str, object] = {"cpus": os.cpu_count() or 0}
    ram = _ram_gb()
    if ram is not None:
        info["ram_gb"] = ram
    try:
        import torch

        info["cuda"] = bool(torch.cuda.is_available())
        if info["cuda"]:
            info["device"] = torch.cuda.get_device_name(0)
    except Exception:  # noqa: BLE001
        info["cuda"] = None
    return info


def _collect_issues(report: dict[str, Any]) -> list[str]:
    """Flatten actionable problems so callers can decide what to fix first."""
    issues = []
    py = report.get("python", {})
    if not py.get("ok"):
        issues.append(f"Python {py.get('version', '?')} < {py.get('required', '3.11+')}")
    for name, info in report.get("modules", {}).items():
        if not info.get("ok") and info.get("required"):
            issues.append(f"missing required module: {name}")
    for name, info in report.get("core_modules", {}).items():
        if not info.get("ok"):
            issues.append(f"core module fails to import: {name}")
    srv = report.get("server", {})
    if srv.get("running") and not srv.get("ready"):
        issues.append("model server is running but not ready (model still loading)")
    return issues


def run_doctor() -> dict[str, Any]:
    report: dict[str, Any] = {
        "python": check_python(),
        "modules": check_modules(),
        "server": check_server(),
        "install": check_install(),
        "sandbox": check_sandbox(),
        "knowledge": check_knowledge(),
        "tools": check_tools(),
        "hardware": check_hardware(),
        "core_modules": check_core_modules(),
        "paths": check_paths(),
    }
    report["healthy"] = not _collect_issues(report)
    report["issues"] = _collect_issues(report)
    return report


def _format_knowledge(knowledge: dict[str, Any]) -> list[str]:
    """Render the offline knowledge section, or nothing when absent."""
    if not knowledge:
        return []
    indexed = knowledge.get("indexed", 0)
    catalogue = knowledge.get("catalogue", 0)
    state = f"{indexed}/{catalogue} commands indexed"
    if not indexed:
        state = "no help index — run `ai kb build`"
    lines = ["Knowledge:", f"  help index {state}"]
    if indexed and knowledge.get("installed") is not None:
        lines.append(f"  installed  {knowledge['installed']} of {catalogue} present in PATH")
    lines.append(f"  path       {knowledge.get('index_path')}")
    if knowledge.get("skills") is not None:
        lines.append(f"  skills     {knowledge['skills']} available")
    if knowledge.get("guides"):
        lines.append(f"  guides     {knowledge['guides']} expert guides")
    return lines


def _format_sandbox(info: dict[str, Any]) -> list[str]:
    """Render the sandbox line; nothing when the section is absent."""
    if not info:
        return []
    detail = str(info.get("status", "")).removeprefix("sandbox: ").strip()
    if not detail:
        return []
    lines = [f"Sandbox:    {detail}"]
    if info.get("enabled") and info.get("network"):
        lines.append("  network:  allowed (AI_SANDBOX_NETWORK=1)")
    return lines


def _format_modules(modules: dict[str, Any]) -> list[str]:
    lines = ["Modules:"]
    for name, info in modules.items():
        if info.get("ok"):
            status = f"v{info.get('version', '?')}"
        else:
            status = "MISSING" + (" (required)" if info.get("required") else " (optional)")
        lines.append(f"  {name:18} {status}")
    return lines


def _format_extras(report: dict[str, Any]) -> list[str]:
    lines = []
    tools = report.get("tools", {})
    if tools:
        lines.append("Tools:")
        for name, path in tools.items():
            lines.append(f"  {name:10} {path or 'not found'}")
    paths = report.get("paths", {})
    if paths:
        lines.extend(["", "Paths:"])
        for path, info in sorted(paths.items()):
            lines.append(f"  {path}: {'found' if info.get('exists') else 'not found'}")
    core = report.get("core_modules", {})
    if core:
        broken = [n for n, i in core.items() if not i.get("ok")]
        if broken:
            lines.extend(["", "Core modules failing to import: " + ", ".join(broken)])
    issues = report.get("issues", [])
    healthy = report.get("healthy", True)
    lines.extend(["", f"Overall: {'healthy' if healthy else 'issues: ' + '; '.join(issues)}"])
    return lines


def format_report(report: dict[str, Any]) -> str:
    """Render a health report.

    Every section is optional: `--json` dumps from older versions, partial
    reports and third-party callers must render instead of raising KeyError.
    """
    py = report.get("python", {})
    required = py.get("required", "3.11+")
    lines = ["ai-cli doctor", "============", ""]
    lines.append(f"Python:     {py.get('version', '?')} "
                 f"{'[OK]' if py.get('ok') else f'[FAIL: need {required}]'}")
    lines.append(f"Executable: {py.get('executable', '?')}")
    hw = report.get("hardware", {})
    if hw:
        accel = "CUDA" if hw.get("cuda") else ("CPU only" if hw.get("cuda") is False else "unknown")
        lines.append(f"Hardware:   {hw.get('cpus')} CPUs, {hw.get('ram_gb', '?')} GB RAM, {accel}")
    lines += [""] + _format_modules(report.get("modules", {})) + [""]
    srv = report.get("server", {})
    state = "READY" if srv.get("ready") else ("LOADING" if srv.get("running") else "stopped")
    lines.append(f"Server:     {srv.get('url', server_url())} [{state}]")
    if srv.get("model"):
        lines.append(f"  model: {srv['model']}")
    lines.append("")
    install = report.get("install", {})
    if install:
        lines.extend(["Install:", f"  launcher   {install.get('launcher')}",
                      f"  modules    {install.get('lib_dir')}", f"  config     {install.get('config')}", ""])
    sandbox_info = report.get("sandbox") or {}
    if sandbox_info:
        lines += _format_sandbox(sandbox_info) + [""]
    knowledge = _format_knowledge(report.get("knowledge", {}))
    if knowledge:
        lines += knowledge + [""]
    lines.extend(_format_extras(report))
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_report(run_doctor()))
