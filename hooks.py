"""Lifecycle hooks for the coding agent, inspired by AlphaCode's ``[hooks]``.

A user configures shell commands in ``~/.ai-cli.json`` (or ``AI_CONFIG_FILE``)::

    {
      "hooks": {
        "pre_tool_timeout_ms": 5000,
        "turn_start": "echo begin",
        "pre_tool": "my-gate.sh",
        "post_tool": "notify-send done",
        "turn_end": "echo finished"
      }
    }

Every hook runs through the same permission gate and audit log as any other
command the agent executes, so a hook can never be a silent execution path.
Hooks inherit the current terminal environment (AlphaCode PR #20 behaviour),
but credential-like values are masked in the audit trail by ``redaction``.

Semantics (match AlphaCode):
  - ``pre_tool`` is a *gate*: a non-zero exit blocks the tool. On timeout it
    fails open (with a warning) so a slow gate cannot wedge the agent.
  - the other hooks are advisory: their output is returned but never blocks.
  - a hook command is never logged verbatim in the model context beyond
    MAX_HOOK_OUTPUT characters.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import audit
import sandbox as sandbox_mod
from autopilot import evaluate, run_command
from redaction import redact

HOOK_NAMES = ("turn_start", "pre_tool", "post_tool", "turn_end")
DEFAULT_TIMEOUT_MS = 5000
MAX_HOOK_OUTPUT = 2000

CONFIG_PATH = Path(
    os.environ.get("AI_CONFIG_FILE", os.path.expanduser("~/.ai-cli.json"))
)


def load_hooks(path: Path | None = None) -> dict[str, Any]:
    """Read the ``hooks`` section from the AI config file.

    ``ai_config.load_config`` deliberately filters unknown keys, so hooks are
    read from the raw JSON here. Missing or malformed config yields no hooks.
    """
    target = Path(path) if path else CONFIG_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    section = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(section, dict):
        return {}
    hooks: dict[str, str | int] = {k: str(v) for k, v in section.items() if k in HOOK_NAMES and v}
    try:
        timeout = int(section.get("pre_tool_timeout_ms", DEFAULT_TIMEOUT_MS))
        hooks["pre_tool_timeout_ms"] = max(1, min(timeout, 120000))
    except (TypeError, ValueError):
        hooks["pre_tool_timeout_ms"] = DEFAULT_TIMEOUT_MS
    return hooks


def run_hook(
    name: str,
    hooks: dict[str, Any],
    *,
    cwd: Path | None = None,
    context: str = "",
    yes: bool = False,
) -> dict[str, Any]:
    """Run one hook. Returns {name, ran, ok, blocked, output, elapsed_ms}.

    ``context`` is exported to the hook as ``AI_HOOK_CONTEXT``; the terminal
    environment is inherited unchanged. The command always passes through the
    permission gate and is written to the audit log.
    """
    result = {"name": name, "ran": False, "ok": True, "blocked": False,
              "output": "", "elapsed_ms": 0}
    command = hooks.get(name)
    if not command or name not in HOOK_NAMES:
        return result

    decision = evaluate(command, assume_yes=yes)
    if not decision.allowed:
        audit.record("hook", command, ok=False,
                     meta={"hook": name, "reason": decision.reason})
        result.update(ran=True, ok=False, blocked=(name == "pre_tool"),
                      output=f"hook blocked: {decision.reason}")
        return result

    env = hook_environment(name, context, cwd)
    timeout_ms = int(hooks.get("pre_tool_timeout_ms", DEFAULT_TIMEOUT_MS))
    started = time.monotonic()
    # Hooks are the user's own trusted configuration, not model output:
    # they inherit the terminal environment and run unsandboxed (explicit
    # off, so a future default change cannot silently sandbox them).
    output, code = run_command(
        command, timeout=max(1, timeout_ms // 1000), env=env,
        sandbox=sandbox_mod.SandboxPolicy(enabled=False, backend="off", trusted=True),
    )
    result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    result["ran"] = True
    return classify_result(result, command, name, output, code, timeout_ms)


def hook_environment(name: str, context: str, cwd: Path | None) -> dict[str, Any]:
    """Build the hook environment: terminal env plus hook metadata."""
    env = dict(os.environ)
    env["AI_HOOK"] = name
    env["AI_HOOK_CONTEXT"] = redact(context)[:MAX_HOOK_OUTPUT]
    if cwd:
        env["AI_CWD"] = str(cwd)
    return env


def classify_result(result: dict[str, Any], command: str, name: str, output: str,
                    code: int, timeout_ms: int) -> dict[str, Any]:
    """Fold command outcome into the result; pre_tool gates fail open on timeout."""
    result["output"] = redact(output)[:MAX_HOOK_OUTPUT]
    if code == 124 or output.startswith("TIMEOUT"):
        result["output"] = (result["output"] + "\n(warning: hook timed out; "
                            "failing open)").strip()
        audit.record("hook", command, ok=False,
                     meta={"hook": name, "timeout_ms": timeout_ms})
        return result
    result["ok"] = code == 0
    result["blocked"] = name == "pre_tool" and code != 0
    audit.record("hook", command, ok=(code == 0),
                 meta={"hook": name, "exit": code})
    if result["blocked"]:
        result["output"] = (result["output"] or f"pre_tool hook exited {code}")
    return result
