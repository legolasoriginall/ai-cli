"""Custom tool plugins for ai-cli.

Drop an executable (script, binary, or plugin.json + entrypoint) into
~/.ai-cli/tools/ and it becomes a tool the agent can call.

Plugin formats:
1. Single executable file (script/binary) with metadata in shebang comments:
   #!/usr/bin/env bash
   # desc: Do my custom thing
   # args: <name> [optional]
   # version: 1.0.0
   echo "doing my thing for $1"

2. Directory with plugin.json manifest:
   ~/.ai-cli/tools/mytool/
     plugin.json      <- required: name, version, entrypoint, description, args
     entrypoint.sh    <- the executable
     lib/             <- optional dependencies

plugin.json schema:
{
  "name": "mytool",
  "version": "1.0.0",
  "description": "Do my custom thing",
  "args": "<name> [optional]",
  "entrypoint": "entrypoint.sh",
  "min_ai_cli_version": "6.0.0",
  "dependencies": []
}

Usage:
  ai plugins list
  ai plugins run mytool arg1 arg2
  ai plugins install <path-to-plugin-dir> [--force]
  ai plugins remove mytool
"""

import json
import os
import subprocess
from typing import Any, cast
from pathlib import Path

import audit
import sandbox as sandbox_mod

PLUGIN_DIR = Path(
    os.environ.get(
        "AI_PLUGIN_DIR",
        os.path.expanduser("~/.ai-cli/tools"),
    )
)

PLUGIN_MANIFEST = "plugin.json"
MIN_AI_CLI_VERSION = "6.0.0"


def _parse_version(v: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in v.split(".")[:3])
    except Exception:
        return (0, 0, 0)


def _check_version(manifest: dict[str, Any]) -> tuple[bool, str]:
    """Check if plugin's min_ai_cli_version is satisfied."""
    min_ver = manifest.get("min_ai_cli_version", "0.0.0")
    if _parse_version(min_ver) > _parse_version(MIN_AI_CLI_VERSION):
        return False, f"requires ai-cli >= {min_ver}, have {MIN_AI_CLI_VERSION}"
    return True, ""


def _load_manifest(plugin_dir: Path) -> dict[str, Any] | None:
    manifest_path = plugin_dir / PLUGIN_MANIFEST
    if not manifest_path.exists():
        return None
    try:
        return cast(dict[str, Any], json.loads(manifest_path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return None


def _meta(script: Path) -> dict[str, Any]:
    name = script.stem
    desc = ""
    args = ""
    version = "0.0.0"
    try:
        for line in script.read_text(encoding="utf-8", errors="ignore").splitlines()[:20]:
            line = line.strip()
            if line.startswith("# desc:"):
                desc = line[len("# desc:"):].strip()
            elif line.startswith("# args:"):
                args = line[len("# args:"):].strip()
            elif line.startswith("# version:"):
                version = line[len("# version:"):].strip()
    except OSError:
        pass
    return {"name": name, "desc": desc, "args": args, "version": version, "path": str(script)}


def _meta_from_dir(plugin_dir: Path) -> dict[str, Any] | None:
    """Read metadata from directory-based plugin with plugin.json."""
    manifest = _load_manifest(plugin_dir)
    if not manifest:
        return None
    ok, msg = _check_version(manifest)
    entrypoint = plugin_dir / manifest.get("entrypoint", "")
    if not entrypoint.exists() or not os.access(entrypoint, os.X_OK):
        return {"name": manifest.get("name", plugin_dir.name),
                "desc": manifest.get("description", ""),
                "args": manifest.get("args", ""),
                "version": manifest.get("version", "0.0.0"),
                "path": str(entrypoint),
                "error": f"entrypoint missing or not executable: {entrypoint}",
                "enabled": False}
    if not ok:
        return {"name": manifest.get("name", plugin_dir.name),
                "desc": manifest.get("description", ""),
                "args": manifest.get("args", ""),
                "version": manifest.get("version", "0.0.0"),
                "path": str(entrypoint),
                "error": msg,
                "enabled": False}
    return {"name": manifest.get("name", plugin_dir.name),
            "desc": manifest.get("description", ""),
            "args": manifest.get("args", ""),
            "version": manifest.get("version", "0.0.0"),
            "path": str(entrypoint),
            "enabled": True}


def list_plugins() -> list[dict[str, Any]]:
    """Return list of plugin metadata dicts."""
    if not PLUGIN_DIR.exists():
        return []
    out = []
    for path in sorted(PLUGIN_DIR.iterdir()):
        if path.is_file() and os.access(path, os.X_OK):
            out.append(_meta(path))
        elif path.is_dir():
            meta = _meta_from_dir(path)
            if meta:
                out.append(meta)
    return out


def find_plugin(name: str) -> Path | None:
    """Find plugin by name (file or directory)."""
    # Check direct executable
    for path in PLUGIN_DIR.iterdir():
        if path.is_file() and path.stem == name and os.access(path, os.X_OK):
            return path
        elif path.is_dir() and path.name == name:
            manifest = _load_manifest(path)
            if manifest:
                entrypoint = path / cast(str, manifest.get("entrypoint", ""))
                if entrypoint.exists() and os.access(entrypoint, os.X_OK):
                    return entrypoint
    return None


def run_plugin(
    name: str,
    args: list[str] | None = None,
    timeout: int = 60,
    sandbox: sandbox_mod.SandboxPolicy | None = None,
) -> tuple[str, int]:
    """Run a plugin. Returns (output, exit_code).

    Plugins are arbitrary executables the model can name (``PLUGIN <name>``),
    so they run under the same OS sandbox as shell commands (SEC-07): the
    plugin directory is bind-mounted read-only (it must stay executable
    inside bwrap), permission grants are merged in by ``prepare_sandbox``,
    and every invocation lands in the audit log. ``sandbox=None`` resolves
    the ambient policy (``AI_SANDBOX``, on by default); pass an explicit
    off policy only for trusted local invocation.
    """
    path = find_plugin(name)
    if not path:
        return f"plugin '{name}' not found", 1
    cmd = [str(path)] + [str(a) for a in (args or [])]
    policy = sandbox if sandbox is not None else sandbox_mod.policy_from_env()
    if policy.enabled and not policy.trusted:
        # The executable itself lives under PLUGIN_DIR; without this bind
        # bwrap would hide $HOME and the plugin could not even start.
        plugin_dir = str(PLUGIN_DIR.resolve())
        if plugin_dir not in policy.read_paths:
            policy = sandbox_mod.SandboxPolicy(
                enabled=policy.enabled,
                backend=policy.backend,
                network=policy.network,
                read_paths=(*policy.read_paths, plugin_dir),
                write_paths=policy.write_paths,
                env=policy.env,
                cpu_seconds=policy.cpu_seconds,
                memory_mb=policy.memory_mb,
                max_processes=policy.max_processes,
                max_file_mb=policy.max_file_mb,
                trusted=policy.trusted,
            )
    audit.record("plugin", name, meta={"args": cmd[1:], "sandbox": policy.enabled})
    try:
        if policy.enabled and not policy.trusted:
            result = sandbox_mod.run_argv_sandboxed(cmd, policy, timeout)
        else:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (result.stdout + result.stderr).strip(), result.returncode
    except subprocess.TimeoutExpired:
        return "plugin timed out", 124
    except sandbox_mod.SandboxUnavailable as exc:
        return f"plugin sandbox unavailable: {exc}", 1
    except Exception as exc:  # noqa: BLE001
        return str(exc), 1


def install_plugin(source: Path, force: bool = False) -> Path:
    """Install a plugin from a directory containing plugin.json."""
    if not source.is_dir():
        raise ValueError(f"source must be a directory: {source}")
    manifest = _load_manifest(source)
    if not manifest:
        raise ValueError(f"no {PLUGIN_MANIFEST} found in {source}")
    name = cast(str, manifest.get("name", source.name))
    dest = PLUGIN_DIR / name
    if dest.exists():
        if not force:
            raise FileExistsError(f"plugin '{name}' already installed (use --force)")
        import shutil
        shutil.rmtree(dest)
    PLUGIN_DIR.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copytree(source, dest)
    # Ensure entrypoint is executable
    entrypoint = dest / cast(str, manifest.get("entrypoint", ""))
    if entrypoint.exists():
        entrypoint.chmod(0o755)
    return dest


def uninstall_plugin(name: str) -> bool:
    """Remove an installed plugin."""
    path = PLUGIN_DIR / name
    if not path.exists():
        return False
    import shutil
    shutil.rmtree(path)
    return True


def format_for_agent() -> str:
    """Describe plugins as agent-callable tools."""
    plugins = list_plugins()
    if not plugins:
        return ""
    lines = ["[Custom tools available]"]
    for p in plugins:
        if not p.get("enabled", True):
            lines.append(f"- PLUGIN {p['name']} {p['args']}: {p['desc']} [DISABLED: {p.get('error', 'unknown')}]")
        else:
            lines.append(f"- PLUGIN {p['name']} {p['args']}: {p['desc']}")
    lines.append("Call with: PLUGIN <name> [args...]")
    return "\n".join(lines)
