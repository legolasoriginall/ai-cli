"""Custom tool plugins for ai-cli.

Drop a small executable shell script or Python file into ~/.ai-cli/tools/
and it becomes a tool the agent can call, in addition to MCP servers.

Plugin file (e.g. ~/.ai-cli/tools/mytool.sh):
  #!/usr/bin/env bash
  # desc: Do my custom thing
  # args: <name> [optional]
  echo "doing my thing for $1"

Usage:
  ai plugins list
  ai plugins run mytool arg1 arg2
"""

import os
import subprocess
from pathlib import Path

PLUGIN_DIR = Path(
    os.environ.get(
        "AI_PLUGIN_DIR",
        os.path.expanduser("~/.ai-cli/tools"),
    )
)


def _meta(script: Path) -> dict:
    name = script.stem
    desc = ""
    args = ""
    try:
        for line in script.read_text(encoding="utf-8", errors="ignore").splitlines()[:15]:
            line = line.strip()
            if line.startswith("# desc:"):
                desc = line[len("# desc:"):].strip()
            elif line.startswith("# args:"):
                args = line[len("# args:"):].strip()
    except OSError:
        pass
    return {"name": name, "desc": desc, "args": args, "path": str(script)}


def list_plugins() -> list:
    if not PLUGIN_DIR.exists():
        return []
    out = []
    for path in sorted(PLUGIN_DIR.iterdir()):
        if path.is_file() and os.access(path, os.X_OK):
            out.append(_meta(path))
    return out


def find_plugin(name: str) -> Path | None:
    for path in PLUGIN_DIR.iterdir():
        if path.is_file() and path.stem == name and os.access(path, os.X_OK):
            return path
    return None


def run_plugin(name: str, args: list | None = None, timeout: int = 60) -> tuple[str, int]:
    """Run a plugin. Returns (output, exit_code)."""
    path = find_plugin(name)
    if not path:
        return f"plugin '{name}' not found", 1
    cmd = [str(path)] + [str(a) for a in (args or [])]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (result.stdout + result.stderr).strip(), result.returncode
    except subprocess.TimeoutExpired:
        return "plugin timed out", 124
    except Exception as exc:  # noqa: BLE001
        return str(exc), 1


def format_for_agent() -> str:
    """Describe plugins as agent-callable tools."""
    plugins = list_plugins()
    if not plugins:
        return ""
    lines = ["[Custom tools available]"]
    for p in plugins:
        lines.append(f"- PLUGIN {p['name']} {p['args']}: {p['desc']}")
    lines.append("Call with: PLUGIN <name> [args...]")
    return "\n".join(lines)
