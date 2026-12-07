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
  ai plugins install <url> <name>  # Install signed plugin from remote
  ai plugins sign <name>           # Sign a local plugin (requires cosign)
  ai plugins verify <name>         # Verify plugin signature
"""

import os
import subprocess
from pathlib import Path

# Ensure the autopilot module is importable for the safety gate
try:
    from plugin_signing import verify_plugin, DEFAULT_POLICY, PluginSignature
    PLUGIN_SIGNING_AVAILABLE = True
except ImportError:
    PLUGIN_SIGNING_AVAILABLE = False
    DEFAULT_POLICY = None
    PluginSignature = None


PLUGIN_DIR = Path(
    os.environ.get(
        "AI_PLUGIN_DIR",
        os.path.expanduser("~/.ai-cli/tools"),
    )
)


# Signature verification policy (can be overridden via environment)
def _get_signing_policy():
    """Get the plugin signing policy, allowing env var overrides."""
    if not PLUGIN_SIGNING_AVAILABLE:
        return None
    from plugin_signing import SigningPolicy
    policy = DEFAULT_POLICY
    # Allow env var to add allowed identities
    extra_identities = os.environ.get("AI_PLUGIN_ALLOWED_IDENTITIES", "").split(",")
    extra_identities = [i.strip() for i in extra_identities if i.strip()]
    if extra_identities:
        policy = SigningPolicy(
            allowed_identities=policy.allowed_identities + extra_identities,
            allowed_issuers=policy.allowed_issuers,
            require_rekor=policy.require_rekor,
            rekor_url=policy.rekor_url,
            allow_unsigned_local=policy.allow_unsigned_local,
            max_signature_age_days=policy.max_signature_age_days,
        )
    return policy


def _verify_plugin_signature(plugin_path: Path) -> tuple[bool, str]:
    """Verify a plugin's signature if signing is available.
    
    Returns (is_valid, reason). If signing not available, returns (True, "signing unavailable").
    """
    if not PLUGIN_SIGNING_AVAILABLE:
        return True, "plugin signing not available (plugin_signing module not found)"
    
    policy = _get_signing_policy()
    if policy is None:
        return True, "no signing policy configured"
    
    return verify_plugin(plugin_path, policy)


def _guard_plugin(command: str, assume_yes: bool = False) -> tuple[bool, str]:
    """Run the safety gate (permissions + dangerous-command check) on a plugin command.
    
    Returns (allowed, reason). If allowed, reason is empty.
    """
    try:
        from autopilot import evaluate
        decision = evaluate(command, assume_yes=assume_yes)
        return decision.allowed, decision.reason or ""
    except Exception:
        # Fail open: if the guard can't run, allow the plugin but log a warning
        import audit
        audit.record("plugin", "guard_error", ok=False, meta={"command": command})
        return True, ""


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


def run_plugin(name: str, args: list | None = None, timeout: int = 60, assume_yes: bool = False, verify_signature: bool = True) -> tuple[str, int]:
    """Run a plugin. Returns (output, exit_code).
    
    The plugin command is first passed through the safety gate (permissions + dangerous-command check).
    If verify_signature=True (default), the plugin's signature is verified before execution.
    Use assume_yes=True to skip confirmation prompts (equivalent to --yes flag).
    """
    path = find_plugin(name)
    if not path:
        return f"plugin '{name}' not found", 1
    
    # Verify plugin signature
    if verify_signature:
        valid, reason = _verify_plugin_signature(path)
        if not valid:
            import audit
            audit.record("plugin", f"signature_verification_failed: {reason}", ok=False, meta={"plugin": name})
            return f"blocked: signature verification failed: {reason}", 3
    
    # Construct the command string for the guard
    cmd_str = str(path)
    if args:
        cmd_str += " " + " ".join(str(a) for a in args)
    
    # Safety gate
    allowed, reason = _guard_plugin(cmd_str, assume_yes)
    if not allowed:
        return f"blocked: {reason}", 3
    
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
