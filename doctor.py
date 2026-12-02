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
    return {
        "version": platform.python_version(),
        "executable": sys.executable,
        "ok": sys.version_info >= (3, 10),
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


def check_hardware() -> dict:
    info = {"cpus": os.cpu_count() or 0}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    info["ram_gb"] = round(int(line.split()[1]) / 1024 / 1024, 1)
                    break
    except (OSError, ValueError):
        pass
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
        "tools": check_tools(),
        "hardware": check_hardware(),
    }


def format_report(report: dict) -> str:
    lines = ["ai-cli doctor", "============", ""]
    py = report["python"]
    lines.append(f"Python:     {py['version']} {'[OK]' if py['ok'] else '[FAIL: need 3.10+]'}")
    lines.append(f"Executable: {py['executable']}")
    hw = report.get("hardware", {})
    if hw:
        accel = "CUDA" if hw.get("cuda") else ("CPU only" if hw.get("cuda") is False else "unknown")
        lines.append(f"Hardware:   {hw.get('cpus')} CPUs, {hw.get('ram_gb', '?')} GB RAM, {accel}")
    lines.append("")
    lines.append("Modules:")
    for name, info in report["modules"].items():
        if info["ok"]:
            status = f"v{info['version']}"
        else:
            status = "MISSING" + (" (required)" if info.get("required") else " (optional)")
        lines.append(f"  {name:18} {status}")
    lines.append("")
    srv = report["server"]
    state = "READY" if srv.get("ready") else ("LOADING" if srv["running"] else "stopped")
    lines.append(f"Server:     {srv['url']} [{state}]")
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
        lines.append(f"  {path}: {'found' if info['exists'] else 'not found'}")
    lines.append("")
    lines.append("Tools:")
    for name, path in report["tools"].items():
        lines.append(f"  {name:10} {path or 'not found'}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_report(run_doctor()))
