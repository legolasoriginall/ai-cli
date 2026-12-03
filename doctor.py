"""Health diagnostics for ai-cli (inspired by `alphacode doctor`)."""

import importlib
import os
import platform
import shutil
import sys
from pathlib import Path

from ai_client import health, is_ready, is_running, server_url

REQUIRED_MODULES = [
    "torch", "transformers", "huggingface_hub", "numpy",
    "regex", "tokenizers", "safetensors",
]

# Only these modules are needed to actually run a model.
REQUIRED_FOR_RUN = {"torch", "transformers", "huggingface_hub", "tokenizers", "safetensors"}


def check_modules() -> dict:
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


def check_python() -> dict:
    # pyproject.toml requires >=3.11; reporting 3.10 as healthy made doctor
    # disagree with the installer and with `pip install`.
    return {
        "version": platform.python_version(),
        "executable": sys.executable,
        "ok": sys.version_info >= (3, 11),
        "required": "3.11+",
    }


def check_server() -> dict:
    running = is_running()
    data = {"running": running, "ready": False, "url": server_url()}
    if running:
        payload = health() or {}
        data["ready"] = is_ready()
        data["health"] = payload
        if payload.get("model"):
            data["model"] = payload["model"]
    return data


def check_install() -> dict:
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


def check_disk(paths: list) -> dict:
    out = {}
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


def check_tools() -> dict:
    names = ["bash", "curl", "git", "python3", "fzf", "jq", "opencode"]
    return {name: shutil.which(name) for name in names}


def check_knowledge() -> dict:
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


def check_hardware() -> dict:
    info = {"cpus": os.cpu_count() or 0}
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


def run_doctor() -> dict:
    return {
        "python": check_python(),
        "modules": check_modules(),
        "server": check_server(),
        "install": check_install(),
        "knowledge": check_knowledge(),
        "tools": check_tools(),
        "hardware": check_hardware(),
    }


def _format_knowledge(knowledge: dict) -> list:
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


def _format_modules(modules: dict) -> list:
    lines = ["Modules:"]
    for name, info in modules.items():
        if info.get("ok"):
            status = f"v{info.get('version', '?')}"
        else:
            status = "MISSING" + (" (required)" if info.get("required") else " (optional)")
        lines.append(f"  {name:18} {status}")
    return lines


def format_report(report: dict) -> str:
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
        lines.append("Install:")
        lines.append(f"  launcher   {install.get('launcher')}")
        lines.append(f"  modules    {install.get('lib_dir')}")
        lines.append(f"  config     {install.get('config')}")
    for path, info in report.get("paths", {}).items():
        lines.append(f"  {path}: {'found' if info.get('exists') else 'not found'}")
    lines.append("")

    knowledge = _format_knowledge(report.get("knowledge", {}))
    if knowledge:
        lines += knowledge + [""]

    tools = report.get("tools", {})
    if tools:
        lines.append("Tools:")
        for name, path in tools.items():
            lines.append(f"  {name:10} {path or 'not found'}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_report(run_doctor()))
