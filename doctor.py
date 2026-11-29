"""Health diagnostics for ai-cli (inspired by `alphacode doctor`)."""

import importlib
import json
import os
import platform
import shutil
import sys
from pathlib import Path

from ai_client import is_running, server_url


REQUIRED_MODULES = [
    "torch", "transformers", "huggingface_hub", "numpy",
    "regex", "tokenizers", "safetensors",
]


def check_modules() -> dict:
    result = {}
    for name in REQUIRED_MODULES:
        try:
            module = importlib.import_module(name)
            version = getattr(module, "__version__", "unknown")
            result[name] = {"ok": True, "version": version}
        except Exception as exc:  # noqa: BLE001
            result[name] = {"ok": False, "error": str(exc)}
    return result


def check_python() -> dict:
    return {
        "version": platform.python_version(),
        "executable": sys.executable,
        "ok": sys.version_info >= (3, 10),
    }


def check_server() -> dict:
    running = is_running()
    data = {"running": running, "url": server_url()}
    if running:
        try:
            import urllib.request
            with urllib.request.urlopen(server_url() + "/health", timeout=3) as resp:
                data["health"] = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            data["error"] = str(exc)
    return data


def check_disk(paths: list) -> dict:
    out = {}
    for path in paths:
        p = Path(path).expanduser()
        if p.exists():
            try:
                out[str(p)] = {
                    "exists": True,
                    "size_bytes": p.stat().st_size if p.is_file() else None,
                }
            except OSError:
                out[str(p)] = {"exists": True, "error": "stat failed"}
        else:
            out[str(p)] = {"exists": False}
    return out


def check_tools() -> dict:
    names = ["bash", "curl", "git", "python3", "fzf", "jq"]
    return {name: shutil.which(name) or None for name in names}


def run_doctor() -> dict:
    return {
        "python": check_python(),
        "modules": check_modules(),
        "server": check_server(),
        "paths": check_disk([
            "/usr/local/bin/ai",
            "/usr/local/lib/ai/ai_engine.py",
            os.path.expanduser("~/.local/lib/ai/ai_engine.py"),
        ]),
        "tools": check_tools(),
    }


def format_report(report: dict) -> str:
    lines = ["ai-cli doctor", "============", ""]
    py = report["python"]
    lines.append(f"Python:   {py['version']} {'[OK]' if py['ok'] else '[FAIL]'}")
    lines.append(f"Executable: {py['executable']}")
    lines.append("")
    lines.append("Modules:")
    for name, info in report["modules"].items():
        status = f"v{info['version']}" if info["ok"] else f"MISSING ({info.get('error', '')})"
        lines.append(f"  {name:18} {status}")
    lines.append("")
    srv = report["server"]
    lines.append(f"Server:   {srv['url']} [{'RUNNING' if srv['running'] else 'stopped'}]")
    if srv.get("health"):
        lines.append(f"  model: {srv['health'].get('model')} cache: {srv['health'].get('cache_size')}")
    lines.append("")
    lines.append("Paths:")
    for path, info in report["paths"].items():
        lines.append(f"  {path}: {'found' if info['exists'] else 'not found'}")
    lines.append("")
    lines.append("Tools:")
    for name, path in report["tools"].items():
        lines.append(f"  {name:8} {path or 'not found'}")
    return "\n".join(lines)
