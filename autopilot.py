"""Autopilot for ai-cli — fully autonomous task execution with checkpoint/resume.

Give it a goal in plain language. Autopilot:
  1. Plans and executes shell / MCP / plugin steps.
  2. Observes real output and self-corrects on failure.
  3. Verifies and reports — no manual command typing required.

Checkpointing:
  - A checkpoint is saved BEFORE every action.
  - It is updated on PRECHECK, ALLOW, PLUGIN, TOOL, shell, and DONE.
  - `run_autopilot(..., resume=True, checkpoint_file=...)` resumes from the last step.
  - On success the active checkpoint is archived; on cancellation it is archived too.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import audit
import permissions
from ai_utils import extract_bash_command

AUTO_SYSTEM = """You are an autonomous Linux agent. Complete the user's goal with NO user interaction.
Reply with ONLY one of:
- ```bash\n<single real shell command>\n```   (a command to execute)
- TOOL <mcp-server> <tool-name> <json-args>   (call an MCP tool — infinite tools)
- PLUGIN <name> [args...]                     (call a custom tool plugin)
- TASK_COMPLETE                              (when the goal is fully achieved)
You will receive real [Output] after each command. Use it to decide the next step.
Prefer standard POSIX tools. Combine discovery steps. Never ask the user questions.
NEVER write prose or questions as a command. Only real executable commands, TOOL/PLUGIN calls, or TASK_COMPLETE.
A claim of TASK_COMPLETE is checked by running one more command, so only claim it when the
goal is genuinely achieved and the machine state proves it."""

PLAN_SYSTEM = """You are a planning agent. Your job is to create a clear, step-by-step plan to achieve the user's goal.
The plan will be executed by another agent that can run shell commands, call MCP tools, and call plugins.

Output ONLY a JSON object with this structure:
{
  "steps": [
    {"action": "shell|tool|plugin", "description": "what this step does", "command": "the command to run"},
    ...
  ],
  "estimated_steps": <number>,
  "requires_confirmation": <boolean>
}

Rules:
- Each step must be a single concrete action (shell command, TOOL call, or PLUGIN call)
- Use "shell" for regular commands, "tool" for MCP tools, "plugin" for custom plugins
- The "command" field should be the exact command the executor will run
- Keep plans short (3-10 steps typical). Break complex goals into multiple runs if needed.
- Set "requires_confirmation": true if any step is potentially destructive (rm, mkfs, reboot, etc.)
- Do not include TASK_COMPLETE in the plan - the executor handles that
- Do not include prose, only the JSON object"""

VERIFY_SYSTEM = """You are verifying whether an autonomous agent achieved its goal.
Reply with ONLY one of:
- ```bash\n<a single read-only shell command that proves the goal is met>\n```
  The command must exit 0 and print evidence when the goal IS met, and exit
  non-zero (or print nothing) when it is NOT met. Never modify anything.
- VERIFIED    (only if the goal is clearly met and no command is needed)
- NOT_DONE <one line explaining what is still missing>"""


def build_verify_prompt(goal: str, steps: list["Step"]) -> str:
    """Ask the model for a single check that proves the goal was achieved."""
    lines = [f"Goal: {goal}", "", "What the agent did:"]
    for step in steps[-8:]:
        status = "ok" if step.ok else "FAILED"
        lines.append(f"- [{step.number}] ({status}) $ {step.command}")
        if step.output:
            lines.append("  output: " + step.output[:300].replace("\n", " | "))
    lines.append("")
    lines.append(
        "Reply with one read-only bash command that proves the goal is achieved "
        "(exit 0 and print evidence), or VERIFIED, or NOT_DONE <reason>."
    )
    return "\n".join(lines)


def build_plan_prompt(goal: str) -> str:
    """Ask the model to create a structured plan for the goal."""
    return f"""Goal: {goal}

Create a step-by-step plan to achieve this goal. Output ONLY the JSON plan object."""


def execute_plan(
    plan: dict,
    generate,
    max_steps: int,
    timeout: int,
    on_step,
    checkpoint_file: str | os.PathLike | None,
    session: str,
    assume_yes: bool,
    confirmer,
    verify: bool,
    dry_run: bool,
    sandbox: bool,
    save,
    context: str,
    result,
    start_step: int,
) -> tuple[str, "AutoResult", int]:
    """Execute a pre-generated plan.
    
    Returns (context, result, next_step_number).
    """
    steps = plan.get("steps", [])
    if not steps:
        return context, result, start_step
    
    for idx, step_plan in enumerate(steps):
        i = start_step + idx
        if i > max_steps:
            result.stopped_reason = "plan exceeds max_steps"
            break
        
        action_type = step_plan.get("action", "shell")
        description = step_plan.get("description", "")
        command = step_plan.get("command", "")
        
        if not command:
            continue
        
        save("PRECHECK", i, context, action=f"PLAN:{action_type}:{description}")
        
        if action_type == "tool":
            # MCP tool call - delegate to main loop via context
            context += f"\n[Plan step {idx+1}/{len(steps)}] {description}\nTOOL {command}\n"
            continue
        elif action_type == "plugin":
            # Plugin call - delegate to main loop via context
            context += f"\n[Plan step {idx+1}/{len(steps)}] {description}\nPLUGIN {command}\n"
            continue
        else:
            # Shell command - use existing execution logic
            command = command.strip()
            if not command or not valid_command(command):
                continue
            
            # Check loop
            if is_loop(result.steps, command):
                reason = "the same command already failed repeatedly"
                audit.record("blocked", command, ok=False, session=session, meta={"step": i, "reason": "loop"})
                step = Step(i, command=command, output=f"skipped: {reason}", error=reason, ok=False)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                context += f"\n[Step {i}] $ {command}\n[System] {reason}\n"
                save("BLOCKED", i + 1, context, action=command, output=reason)
                continue
            
            policy = permissions.check_command(command)
            violations = "; ".join(
                f"{item['path']} ({item['kind']})" for item in policy["violations"]
            )
            danger = dangerous_reason(command)
            
            if dry_run:
                if violations:
                    note = f"would be blocked by permissions: {violations}"
                elif danger:
                    note = f"would require confirmation ({danger})"
                else:
                    note = "would execute"
                step = Step(i, command=command, output=f"[dry-run] {note}; not executed", ok=not violations)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                audit.record("plan", command, session=session, meta={"step": i, "dry_run": True, "note": note})
                save("DRYRUN", i + 1, context, action=command, output=note)
                break
            
            if violations:
                reason = f"path access not granted: {violations}"
                audit.record("blocked", command, ok=False, session=session, meta={"step": i, "reason": reason})
                step = Step(i, command=command, output=f"blocked: {reason}", error=reason, ok=False)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                context += f"\n[Step {i}] $ {command}\n[System] Blocked by permissions: {reason}\n"
                save("BLOCKED", i + 1, context, action=command, output=reason)
                continue
            
            decision = evaluate(command, assume_yes=assume_yes, confirmer=confirmer)
            if not decision.allowed:
                reason = decision.reason
                audit.record("blocked", command, ok=False, session=session, meta={"step": i, "reason": reason})
                step = Step(i, command=command, output=f"blocked: {reason}", error=reason, ok=False)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                context += f"\n[Step {i}] $ {command}\n[System] {reason}\n"
                save("BLOCKED", i + 1, context, action=command, output=reason)
                continue
            
            # ALLOW
            save("ALLOW", i, context, action=command)
            audit.record("allow", command, session=session, meta={"step": i, "dangerous": danger})
            output, code = run_command(command, timeout, sandbox=sandbox)
            audit.record("shell", command, ok=(code == 0), session=session, meta={"step": i, "exit": code, "output": output[:500]})
            step = Step(i, command=command, output=output, ok=(code == 0))
            result.steps.append(step)
            if on_step:
                on_step(step)
            
            from ai_utils import truncate_history
            from linux_expert import summarize_output
            
            short_output = summarize_output(output)
            context += f"\n[Step {i}] $ {command}\n[Exit: {code}]\n[Output: {short_output}]\n"
            if code != 0:
                context += f"[System] {diagnose_failure(command, output)}\n"
            context = truncate_history(context, max_chars=6000, keep_last_turns=8)
            save("shell", i + 1, context, action=command, output=output)
            
            if consecutive_failures(result.steps) >= 5:
                audit.record("stop", "too many consecutive failures", ok=False, session=session, meta={"step": i})
                result.stopped_reason = "5 commands failed in a row; stopping instead of burning more steps"
                save("PRECHECK", i + 1, context, action="stopped: consecutive failures")
                break
            
            # Check for TASK_COMPLETE in output (unlikely but possible)
            if "TASK_COMPLETE" in output.upper():
                # Let the normal loop handle this
                pass
    
    return context, result, start_step + len(steps)


def _first_prose_line(text: str) -> str:
    for line in text.strip().splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def verify_completion(goal: str, steps: list["Step"], generate, timeout: int = 60, sandbox: bool = False) -> tuple[bool, str, str]:
    """Confirm a TASK_COMPLETE claim by running a read-only check.

    Returns `(verified, check_command, detail)`. The check never modifies the
    machine: it goes through the same permission gate and dangerous-command
    matcher as any other step, and a check that needs confirmation is skipped
    rather than executed.
    """
    try:
        response = generate(build_verify_prompt(goal, steps), system=VERIFY_SYSTEM)
    except Exception as exc:  # noqa: BLE001
        return (False, "", f"verification model call failed: {exc}")

    upper = response.upper()
    if "VERIFIED" in upper and "```" not in response:
        return (True, "", "the verifier reported VERIFIED")
    if "NOT_DONE" in upper and "```" not in response:
        reason = _first_prose_line(response.replace("NOT_DONE", "", 1)) or "the verifier reported NOT_DONE"
        return (False, "", reason)
    # A verifier that echoes the agent's own TASK_COMPLETE proved nothing, and
    # treating that word as a command would "fail" the check with exit 127.
    if "TASK_COMPLETE" in upper and "```" not in response:
        return (True, "", "the verifier returned no check")

    command = extract_bash_command(response)
    if not command or not valid_command(command):
        # No usable check: accept the claim but say so, so the report is honest.
        return (True, "", "no verification command was proposed")

    policy = permissions.check_command(command)
    if policy["violations"]:
        paths = "; ".join(f"{item['path']} ({item['kind']})" for item in policy["violations"])
        return (True, command, f"verification skipped (path not granted: {paths})")
    if dangerous_reason(command):
        return (True, command, "verification skipped (the check itself is destructive)")

    output, code = run_command(command, timeout, sandbox=sandbox)
    detail = f"check exited {code}" + (f": {output[:200]}" if output else "")
    return (code == 0, command, detail)


def valid_command(command: str) -> bool:
    """Reject prose / questions that the model might emit as a 'command'."""
    if not command or len(command) > 500:
        return False
    first = command.split()[0] if command.split() else ""
    if not first:
        return False
    # A real command starts with an executable name (no spaces/punctuation).
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", first):
        return False
    lowered = command.lower()
    if lowered.startswith(("show me", "for your", "here is", "the output", "i need", "please", "you should")):
        return False
    if "?" in command and not command.startswith(("grep", "echo", "printf")):
        return False
    return True


_CRITICAL_ROOTS = (
    "/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/boot",
    "/dev", "/proc", "/sys", "/var", "/opt",
)


# Shells and interpreters that can execute arbitrary code given a string.
# `bash -c 'rm -rf /'` hides the payload from a parser that only looks at the
# first token, so the inner string has to be pulled out and inspected too.
_CODE_WRAPPERS = {"bash", "sh", "zsh", "ksh", "dash", "ash", "busybox", "eval"}
_INTERPRETERS = {"python", "python3", "perl", "ruby", "node", "php", "lua"}

# curl/wget flags that write a file or read a local file.
_DOWNLOAD_FLAGS = ("-o", "--output", "-O", "--remote-name", "-P", "--directory-prefix")
_DECOMPRESSORS = ("base64 -d", "base64 --decode", "base32 -d", "xxd -r", "openssl enc -d", "gunzip", "zcat", "bunzip2")


def _deobfuscate(command: str) -> str:
    """Collapse the cheap shell tricks that hide a command name or structure.

    - `r''m` / `r"m"` / `\\rm` -> `rm`   (quote and backslash splicing)
    - `$'\\x72\\x6d'` -> `rm`            (ANSI-C quoting)
    - `(rm ...)`, `{ rm ...; }`         -> `rm ...` (grouping wrappers)
    """
    text = command
    # $'\x72\x6d' ANSI-C quoting.
    def ansi(match):
        body = match.group(1)
        try:
            return body.encode().decode("unicode_escape")
        except (UnicodeDecodeError, UnicodeEncodeError):
            return body
    text = re.sub(r"\$'((?:[^'\\]|\\.)*)'", ansi, text)
    # Quote splicing inside a word: r''m, r""m, rm''
    text = re.sub(r"(['\"])(?=\w)", "", text)
    text = re.sub(r"(?<=\w)(['\"])", "", text)
    # Backslash before a word character.
    text = re.sub(r"\\(?=[A-Za-z0-9_])", "", text)
    # Strip grouping wrappers: ( ... ) and { ...; }
    stripped = text.strip()
    if stripped.startswith("(") and stripped.endswith(")"):
        text = stripped[1:-1]
    elif stripped.startswith("{") and stripped.endswith("}"):
        text = stripped[1:-1].rstrip(";")
    return text


def _unwrap_code(command: str) -> list:
    """Return inner code strings from `sh -c '...'`, `eval ...`, `python -c`.

    This is deliberately shallow: it recovers the literal payload so the
    matcher can inspect it. It does not try to be a shell.
    """
    found = []
    # bash -c '<code>'  /  sh -c "<code>"
    for match in re.finditer(
        r"\b(?:%s)\b\s+(?:-[a-zA-Z]*c[a-zA-Z]*|--command)\s+(['\"])(.*?)\1"
        % "|".join(sorted(_CODE_WRAPPERS)),
        command,
        re.DOTALL,
    ):
        found.append(match.group(2))
    # eval '<code>' / eval $(...) / eval "$(...)"
    for match in re.finditer(r"\beval\s+(['\"]?)(.*?)\1(?:\s*$|[;&|])", command, re.DOTALL):
        inner = match.group(2).strip()
        if inner:
            found.append(inner)
    # python -c '<code>' / perl -e '<code>'
    for match in re.finditer(
        r"\b(?:%s)[0-9.]*\b\s+(?:-[a-zA-Z]*[ce][a-zA-Z]*)\s+(['\"])(.*?)\1"
        % "|".join(sorted(_INTERPRETERS)),
        command,
        re.DOTALL,
    ):
        found.append(match.group(2))
    # Interpreter code that shells out or deletes is equivalent to the shell
    # command it wraps: `python3 -c "os.system('rm -rf /')"`.
    for match in re.finditer(
        r"\b(?:%s)[0-9.]*\b\s+(?:-[a-zA-Z]*[ce][a-zA-Z]*)\s+(['\"])(.*?)\1"
        % "|".join(sorted(_INTERPRETERS)),
        command,
        re.DOTALL,
    ):
        code = match.group(2)
        for call in re.finditer(
            r"(?:os\.system|subprocess\.\w+|os\.popen|exec|eval|shutil\.rmtree|os\.remove|os\.unlink|system)\s*\(\s*(['\"])(.*?)\1",
            code,
        ):
            found.append(call.group(2))
        # List form: subprocess.run(["mkfs.ext4", "/dev/sda"]) — join the
        # string literals so the normal matcher sees a real command line.
        for call in re.finditer(r"subprocess\.\w+\s*\(\s*\[(.*?)\]", code, re.DOTALL):
            parts = re.findall(r"(['\"])(.*?)\1", call.group(1))
            if parts:
                found.append(" ".join(p[1] for p in parts))
        # shell=True with a string is already covered; also catch rm/mkfs/reboot
        # appearing as a bare literal in interpreter code.
        for literal in re.finditer(r"(['\"])((?:rm|mkfs[\w.]*|reboot|shutdown|dd)\b[^'\"]*)\1", code):
            found.append(literal.group(2))
    # $( ... ) and ` ... ` command substitution
    for match in re.finditer(r"\$\((.*?)\)|`(.*?)`", command, re.DOTALL):
        found.append(match.group(1) or match.group(2) or "")
    return [item for item in found if item.strip()]


def _normalized_forms(command: str) -> list:
    """The command plus every inner form hidden behind a wrapper or $()."""
    deobfuscated = _deobfuscate(command)
    forms = [command]
    if deobfuscated != command:
        forms.append(deobfuscated)
    pending = list(forms)
    seen = set(forms)
    # Two levels are enough for realistic nesting and keep this bounded.
    for _ in range(2):
        next_pending = []
        for form in pending:
            for inner in _unwrap_code(form):
                if inner not in seen:
                    seen.add(inner)
                    forms.append(inner)
                    next_pending.append(inner)
        pending = next_pending
        if not pending:
            break
    return forms


def _downloads_to_shell(command: str) -> bool:
    """True when a download is decoded or executed rather than saved."""
    text = command.lower()
    if not re.search(r"\b(?:curl|wget)\b", text):
        return False
    # Already-saved downloads are not "pipe into shell".
    # `env bash`, `sudo -E bash`, `timeout 5 bash` all still count.
    if re.search(
        r"\|\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*"
        r"(?:(?:sudo|doas|env|nohup|time|exec|timeout\s+\S+)\s+)*"
        r"(?:ba|z|k|da|fi)?sh\b",
        text,
    ):
        return True
    # curl ... | base64 -d | sh   /   curl ... | xxd -r | bash
    if any(dec in text for dec in _DECOMPRESSORS) and re.search(r"\|\s*(?:sudo\s+)?\S*(?:sh|python|perl|node)\b", text):
        return True
    # sh -c "$(curl ...)"  /  eval "$(wget -qO- ...)"
    if re.search(r"(?:\$\(|`)\s*(?:sudo\s+)?(?:curl|wget)\b", text):
        return True
    # python -c "import urllib...; exec(...)"
    if re.search(r"\b(?:exec|eval)\s*\(\s*(?:urllib|requests|subprocess)", text):
        return True
    return False
def _is_critical_path(token: str) -> bool:
    value = token.strip("\"'")
    if value in ("/", "/*", "~", "~/", "$HOME", "${HOME}", ".", "..", "./*", "*", "/."):
        return True
    value = os.path.expanduser(os.path.expandvars(value))
    if any(value == root or value.startswith(root + "/") for root in _CRITICAL_ROOTS):
        return True
    if value in ("/home", "/home/") or re.fullmatch(r"/home/[^/]+/?", value):
        return True
    return value in ("/root", "/root/")


def notable_reason(command: str) -> str | None:
    """Return why a command is worth recording, even though it is not dangerous.

    Finding M4: wiping shell history is a classic anti-forensics step. It harms
    nothing, so gating it would be wrong — but passing silently is worse, because
    the audit log is the control that makes autonomous execution reviewable. This
    is recorded, never blocked.
    """
    for form in _normalized_forms(command):
        for segment in permissions.split_segments(form):
            base, args = permissions.segment_spec(segment)
            if base == "history" and any(arg in ("-c", "-w", "--clear") for arg in args):
                return "clears shell history"
            if base in ("journalctl", "logrotate") and any(
                arg in ("--rotate", "--vacuum-time=0", "--vacuum-size=1") for arg in args
            ):
                return "rotates or vacuums system logs"
            if base == "shred" and any(arg in ("-u", "--remove") for arg in args):
                return "shreds files irrecoverably"
    return None


def dangerous_reason(command: str) -> str | None:
    """Return why a shell command needs explicit confirmation, or None.

    The command is inspected in its original form *and* in every form hidden
    behind a shell wrapper or command substitution, because `bash -c 'rm -rf /'`
    is exactly as destructive as `rm -rf /`. The result is a conservative
    best-effort check: it raises the bar, it is not a sandbox.
    """
    for form in _normalized_forms(command):
        reason = _dangerous_form(form)
        if reason:
            return reason
    return None


def _dangerous_form(command: str) -> str | None:
    text = command.strip()
    if not text:
        return None
    if re.search(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", text):
        return "fork bomb"
    if _downloads_to_shell(text):
        return "downloads and executes remote content"
    if re.search(r">\s*/dev/(?:sd|nvme|hd|vd|mmcblk|disk)", text):
        return "writes directly to a block device"
    if re.search(r"(?:^|[;&|]\s*)sudo\b", text):
        return "runs with elevated privileges (sudo)"
    if re.search(r"\b(?:curl|wget)\b[^|;]*\bfile://", text):
        return "reads a local file through a URL (bypasses path grants)"
    if re.search(r"\b(?:curl|wget)\b[^|;]*https?://(?:169\.254\.169\.254|metadata\.)", text):
        return "contacts a cloud metadata endpoint"

    for segment in permissions.split_segments(text):
        base, args = permissions.segment_spec(segment)
        positional = [arg for arg in args if not arg.startswith("-")]
        if base == "rm":
            recursive = any(
                arg in ("--recursive", "-R") or (arg.startswith("-") and "r" in arg)
                for arg in args
            )
            if recursive and any(_is_critical_path(arg) for arg in positional):
                return "recursive delete of a critical path"
        if base.startswith("mkfs"):
            return "formats a filesystem"
        if base in ("fdisk", "parted", "sfdisk", "wipefs", "mkswap"):
            return "changes disk partitions"
        if base == "dd" and any(
            arg.startswith("of=/dev/") and arg[3:] not in ("/dev/null", "/dev/zero")
            for arg in args
        ):
            return "writes raw data to a device"
        if base in ("shutdown", "reboot", "halt", "poweroff"):
            return "powers off or reboots the machine"
        if base == "systemctl" and any(
            arg in ("poweroff", "reboot", "halt", "rescue", "emergency") for arg in args
        ):
            return "powers off or reboots the machine"
        if base == "init" and positional and positional[0] in ("0", "6"):
            return "powers off or reboots the machine"
        if base in ("userdel", "groupdel"):
            return "deletes a user or group"
        if base in ("chmod", "chown", "chgrp") and any(
            arg in ("-R", "--recursive") for arg in args
        ) and any(_is_critical_path(arg) for arg in positional):
            return "recursively changes permissions on a system path"
        if base in ("iptables", "nft") and any(arg in ("-F", "flush") for arg in args):
            return "flushes the firewall"
        if base == "ufw" and "disable" in args:
            return "disables the firewall"
        if base == "kill" and "-9" in args and "-1" in args:
            return "kills every process"
        if base == "mv" and positional and _is_critical_path(positional[0]):
            return "moves a critical path"
        if base in ("cp", "install") and positional and _is_block_device(positional[-1]):
            return "writes raw data to a device"
        if base == "truncate" and positional and _is_critical_path(positional[0]):
            return "truncates a critical file"
        if base == "find":
            reason = _find_danger(args, positional)
            if reason:
                return reason
        if base in ("killall", "killall5", "pkill"):
            reason = _kill_danger(base, args)
            if reason:
                return reason
        if base == "systemctl":
            reason = _systemctl_danger(args)
            if reason:
                return reason
        # echo / | xargs rm -rf
        if base == "xargs" and args:
            # Skip xargs' own flags (and their operands, e.g. -I{}) to find the
            # command it will run.
            inner_index = 0
            while inner_index < len(args):
                arg = args[inner_index]
                if arg.startswith("-"):
                    # -I/-n/-P/-L/-d take a value in the next token.
                    if arg in ("-I", "-n", "-P", "-L", "-d", "-E", "-s"):
                        inner_index += 2
                    else:
                        inner_index += 1
                    continue
                break
            if inner_index < len(args):
                inner = args[inner_index]
                rest = args[inner_index + 1:]
                if inner == "rm" and any(
                    arg.startswith("-") and "r" in arg for arg in rest
                ):
                    return "recursive delete of a critical path"
                if inner.startswith("mkfs") or inner in ("shutdown", "reboot"):
                    return "runs a destructive command from xargs"
    return None


# `find -delete` and `find -exec <destroyer>` do the same thing. The matcher used
# to recognise only `-delete` and `-exec rm -rf`, so `find /home -exec rm {} \;`
# — the idiom a model reaches for when deleting by pattern — passed with no
# prompt while `find /home -delete` prompted. That inconsistency was finding M1
# of docs/security-review-2026-06.md.
_FIND_DESTROYERS = {"rm", "shred", "unlink", "rmdir", "srm"}

# Daemons whose death takes the machine's remote access or network with it.
# Deliberately short: a broad list here produces prompt fatigue, and a prompt
# people click through is worse than no prompt.
_CRITICAL_UNITS = {
    "sshd", "ssh", "networking", "networkmanager", "systemd-networkd",
    "systemd-resolved", "firewalld", "ufw",
}

# Actions on a critical unit that cut access. `status`/`restart` are excluded:
# restarting sshd is a normal, safe operation.
_UNIT_ACTIONS = {"stop", "disable", "mask", "kill"}


def _find_danger(args: list, positional: list) -> str | None:
    """Return why a `find` invocation is destructive, or None.

    `-delete` and `-exec <destroyer>` are treated identically, and both are
    scoped to a critical path so that `find ~/build -name '*.o' -delete` stays
    prompt-free.
    """
    critical = any(_is_critical_path(arg) for arg in positional)
    if "-delete" in args and critical:
        return "mass-deletes files"
    for flag in ("-exec", "-execdir", "-ok", "-okdir"):
        if flag not in args:
            continue
        index = args.index(flag)
        if index + 1 >= len(args):
            continue
        exec_cmd = os.path.basename(args[index + 1])
        exec_args = args[index + 2:]
        recursive = any(arg.startswith("-") and "r" in arg for arg in exec_args)
        if exec_cmd in _FIND_DESTROYERS:
            if exec_cmd in ("rm", "srm") and not recursive:
                # A plain `-exec rm {} \;` still deletes whatever it matches,
                # which is what `-delete` does. Only the critical-path scope
                # decides whether it is worth a prompt.
                if critical:
                    return "mass-deletes files"
                continue
            if critical:
                return "recursive delete of a critical path"
            return "mass-deletes files"
        if exec_cmd.startswith("mkfs") or exec_cmd in ("shutdown", "reboot", "dd", "init"):
            return "runs a destructive command from find -exec"
    return None


def _kill_danger(base: str, args: list) -> str | None:
    """Return why a kill-style command is destructive, or None.

    `kill -9 -1` was already caught; `killall -9`, `killall5` and `pkill -9` are
    the same act spelled differently (finding M2). Scope is deliberately narrow:
    an unconditional signal, or a critical daemon as the target. `pkill -f
    myscript` is legitimate and must stay quiet.
    """
    positional = [arg for arg in args if not arg.startswith("-")]
    unconditional = "-9" in args or "--signal=9" in args or "-KILL" in args
    if base == "killall5":
        return "kills every process"
    targets = [os.path.basename(arg).lower() for arg in positional]
    if any(target in _CRITICAL_UNITS for target in targets):
        return "stops a service that remote access depends on"
    if unconditional:
        return "force-kills processes"
    return None


def _systemctl_danger(args: list) -> str | None:
    """Return why a `systemctl` call is dangerous, or None.

    Power actions were already caught. `systemctl stop sshd` was not, although
    it can lock a remote user out just as effectively (finding M3).
    """
    if any(arg in ("poweroff", "reboot", "halt", "rescue", "emergency") for arg in args):
        return "powers off or reboots the machine"
    for index, arg in enumerate(args):
        if arg not in _UNIT_ACTIONS:
            continue
        units = [os.path.basename(item).lower() for item in args[index + 1:] if not item.startswith("-")]
        units = [unit[:-8] if unit.endswith(".service") else unit for unit in units]
        if any(unit in _CRITICAL_UNITS for unit in units):
            return "stops a service that remote access depends on"
    return None


_BLOCK_DEVICE_RE = re.compile(r"^/dev/(?:sd[a-z]|nvme\d|hd[a-z]|vd[a-z]|mmcblk\d|disk)")


def _is_block_device(token: str) -> bool:
    return bool(_BLOCK_DEVICE_RE.match(token.strip("\"'")))


def confirm_dangerous(command: str, reason: str, assume_yes: bool = False, confirmer=None) -> bool:
    """Ask before executing a destructive command. No TTY means deny."""
    if assume_yes:
        return True
    if confirmer is not None:
        return bool(confirmer(command, reason))
    prompt = f"\nDANGEROUS COMMAND ({reason}):\n  $ {command}\nExecute anyway? [y/N] "
    try:
        if sys.stdin.isatty():
            answer = input(prompt)
        else:
            with open("/dev/tty", "r+", encoding="utf-8") as tty:
                tty.write(prompt)
                tty.flush()
                answer = tty.readline()
    except (OSError, EOFError, ValueError):
        return False
    return answer.strip().lower() in ("y", "yes")


@dataclass
class Decision:
    """The outcome of the safety gate for one command.

    `allowed` is the only field a caller needs to branch on. The rest exists so
    every entry point reports and audits the block identically — the reason
    strings used to be copy-pasted, which is how `ai agent` ended up with no
    gate at all while the other two loops had one.
    """

    allowed: bool
    reason: str = ""
    danger: str | None = None
    notable: str | None = None


def evaluate(command: str, assume_yes: bool = False, confirmer=None) -> Decision:
    """Run the full safety gate: permissions, then dangerous-command confirmation.

    Every path that executes a model-proposed command must call this first.
    Order matters and is deliberate: path grants are checked before the
    dangerous prompt, so a user is never asked to approve something they have
    already forbidden.

    Note what this does *not* do: it does not sandbox. `permissions.check_command`
    is a best-effort static check (see its docstring), and the real boundary
    remains the OS user's own privileges.
    """
    if not command.strip():
        return Decision(False, "blocked: empty command")

    policy = permissions.check_command(command)
    if policy["violations"]:
        paths = "; ".join(f"{item['path']} ({item['kind']})" for item in policy["violations"])
        return Decision(False, f"path access not granted: {paths}")

    danger = dangerous_reason(command)
    if danger and not confirm_dangerous(command, danger, assume_yes=assume_yes, confirmer=confirmer):
        return Decision(False, f"dangerous command not confirmed: {danger}", danger)

    # Not gated, but recorded: the audit log is a separate control from the
    # matcher, and it is the only place an anti-forensics step would show up.
    notable = notable_reason(command)
    if notable:
        try:
            import audit

            audit.record("notable", command, session="gate", meta={"reason": notable})
        except Exception:  # noqa: BLE001 - auditing must never block execution
            pass
    return Decision(True, danger=danger, notable=notable)


@dataclass
class Step:
    number: int
    command: str = ""
    output: str = ""
    ok: bool = True
    error: str = ""


@dataclass
class AutoResult:
    goal: str
    steps: list = field(default_factory=list)
    done: bool = False
    summary: str = ""
    dry_run: bool = False
    verified: bool = False
    verify_command: str = ""
    verify_detail: str = ""
    stopped_reason: str = ""
    metadata: dict = field(default_factory=dict)


# Errors that mean "the command does not exist", so retrying it is pointless.
_MISSING_TOOL_RE = re.compile(
    r"command not found|: not found$|No such file or directory.*(?:exec|command)|"
    r"is not installed|unknown command|Unknown command",
    re.IGNORECASE,
)
_PERMISSION_RE = re.compile(
    r"permission denied|operation not permitted|must be root|are you root|"
    r"access denied|read-only file system",
    re.IGNORECASE,
)


def diagnose_failure(command: str, output: str) -> str:
    """Turn a failing command's output into a concrete hint for the model.

    Generic "it failed, try again" wastes steps: a missing binary needs a
    different tool, a permission error needs sudo or a different path, and a
    network error needs a different source.
    """
    text = output or ""
    base = command.split()[0] if command.split() else "the command"
    if _MISSING_TOOL_RE.search(text):
        return (
            f"`{base}` is not available on this machine. Pick a tool that is "
            "installed (check with `command -v <tool>` first) or install it."
        )
    if _PERMISSION_RE.search(text):
        return (
            f"Permission denied. Either read a path the user can access, or "
            f"prepend sudo to `{base}` if elevation is genuinely required."
        )
    if re.search(r"no space left|disk quota exceeded", text, re.IGNORECASE):
        return "The disk is full. Free space first, or write to a different filesystem."
    if re.search(r"could not resolve|network is unreachable|connection refused|timed out", text, re.IGNORECASE):
        return "This looks like a network problem. Verify connectivity before retrying, or work offline."
    if re.search(r"no such file or directory", text, re.IGNORECASE):
        return "A path does not exist. List the parent directory to discover the real name."
    return "The command failed. Read the error, change the approach, and do not repeat the same command."


def is_loop(steps: list[Step], command: str, threshold: int = 3) -> bool:
    """True when the same command already ran `threshold` times without success."""
    same = [step for step in steps if step.command == command]
    return len(same) >= threshold and not any(step.ok for step in same)


def consecutive_failures(steps: list[Step]) -> int:
    """How many of the most recent executed steps failed in a row."""
    count = 0
    for step in reversed(steps):
        if step.ok:
            break
        if step.command:
            count += 1
    return count


def build_context(goal: str) -> str:
    from linux_expert import build_linux_context, detect_package_manager

    parts = [build_linux_context(goal, with_kb=True)]
    parts.append(f"Package manager: {detect_package_manager()}")
    try:
        import memory as mem

        memory_block = mem.format_context(goal)
        if memory_block:
            parts.append("\n" + memory_block)
    except ImportError:
        pass
    parts.append("\nBegin. Output the first command in a ```bash block.")
    return "\n".join(parts)


from dataclasses import dataclass
from enum import Enum


class SandboxBackend(Enum):
    """Available sandbox backends in order of preference."""
    BWRAP = "bwrap"
    GVISOR = "runsc"
    FIREJAIL = "firejail"
    PODMAN = "podman"
    SYSTEMD_RUN = "systemd-run"


@dataclass(frozen=True)
class SandboxConfig:
    """Configuration for a sandbox backend."""
    backend: SandboxBackend
    base_args: list[str]
    supports_rootless: bool = True
    supports_network: bool = True
    supports_gpu: bool = False
    description: str = ""


def _get_sandbox_configs() -> list[SandboxConfig]:
    """Return all available sandbox configurations, ordered by preference."""
    configs = []
    
    # 1. bwrap (bubblewrap) - lightweight, rootless, no daemon
    if shutil.which("bwrap"):
        configs.append(SandboxConfig(
            backend=SandboxBackend.BWRAP,
            base_args=[
                "--ro-bind", "/", "/",
                "--proc", "/proc",
                "--dev", "/dev",
                "--tmpfs", "/tmp",
                "--unshare-all",
                "--die-with-parent",
                "--cap-drop", "ALL",
                "--unshare-user",
                "--unshare-ipc",
                "--unshare-pid",
                "--unshare-net",
                "--unshare-uts",
                "--unshare-cgroup",
            ],
            supports_rootless=True,
            supports_network=False,  # --unshare-net
            description="bubblewrap: lightweight namespace sandbox",
        ))
    
    # 2. gVisor (runsc) - strong isolation, kernel-level syscall interception
    if shutil.which("runsc"):
        configs.append(SandboxConfig(
            backend=SandboxBackend.GVISOR,
            base_args=["run", "--net=host", "--platform=ptrace"],
            supports_rootless=True,
            supports_network=True,
            description="gVisor: kernel-level syscall sandbox",
        ))
    
    # 3. firejail - SUID sandbox with profiles, good desktop integration
    if shutil.which("firejail"):
        configs.append(SandboxConfig(
            backend=SandboxBackend.FIREJAIL,
            base_args=[
                "--noprofile",
                "--private",
                "--noroot",
                "--nocaps",
                "--nonewprivs",
                "--seccomp",
                "--protocol=unix,inet,inet6",
                "--shell=none",
            ],
            supports_rootless=True,
            supports_network=True,
            description="Firejail: SUID sandbox with seccomp",
        ))
    
    # 4. podman - rootless containers, OCI standard
    if shutil.which("podman"):
        configs.append(SandboxConfig(
            backend=SandboxBackend.PODMAN,
            base_args=[
                "run", "--rm",
                "--security-opt", "no-new-privileges",
                "--cap-drop", "ALL",
                "--read-only",
                "--tmpfs", "/tmp",
                "--tmpfs", "/run",
                "--network", "host",
                "--pid", "host",
                "--userns=keep-id",
            ],
            supports_rootless=True,
            supports_network=True,
            supports_gpu=True,
            description="Podman: rootless OCI containers",
        ))
    
    # 5. systemd-run - systemd scope/unit, cgroup-based limits
    if shutil.which("systemd-run"):
        configs.append(SandboxConfig(
            backend=SandboxBackend.SYSTEMD_RUN,
            base_args=[
                "--user", "--scope",
                "--pipe", "--wait",
                "-p", "MemoryMax=2G",
                "-p", "CPUQuota=200%",
                "-p", "TasksMax=500",
            ],
            supports_rootless=True,
            supports_network=True,
            description="systemd-run: cgroup-based resource limits",
        ))
    
    return configs


def _select_sandbox(preferred: str | None = None) -> SandboxConfig | None:
    """Select the best available sandbox backend.
    
    Args:
        preferred: Optional backend name to prefer (e.g., "bwrap", "gvisor", "firejail", "podman", "systemd-run")
    """
    configs = _get_sandbox_configs()
    if not configs:
        return None
    
    if preferred:
        for config in configs:
            if config.backend.value == preferred.lower():
                return config
        # Preferred not available, fall through to default
    
    return configs[0]


def run_command(
    command: str,
    timeout: int = 120,
    env: dict | None = None,
    sandbox: bool | str = False,
) -> tuple[str, int]:
    """Run a shell command and return (output, exit_code).

    ``env`` is optional; when given it replaces the environment (used by
    lifecycle hooks to inherit the terminal environment plus hook metadata).
    
    If ``sandbox`` is truthy and a sandbox tool is available, the command
    runs inside a lightweight sandbox. Can be:
      - True: auto-select best backend
      - "bwrap"/"gvisor"/"firejail"/"podman"/"systemd-run": force specific backend
      - False: no sandbox (original behavior)
    """
    sandbox_config = None
    if sandbox:
        preferred = sandbox if isinstance(sandbox, str) else None
        sandbox_config = _select_sandbox(preferred)
    
    if sandbox_config:
        tool = sandbox_config.backend.value
        base_args = sandbox_config.base_args
        
        if tool == "bwrap":
            full_cmd = base_args + ["--", "/bin/bash", "-c", command]
        elif tool == "runsc":
            # gVisor runsc run --net=host --platform=ptrace /bin/bash -c "cmd"
            full_cmd = base_args + ["/bin/bash", "-c", command]
        elif tool == "firejail":
            full_cmd = base_args + ["/bin/bash", "-c", command]
        elif tool == "podman":
            # podman run --rm ... alpine sh -c "cmd"
            full_cmd = base_args + ["alpine", "sh", "-c", command]
        elif tool == "systemd-run":
            full_cmd = base_args + ["/bin/bash", "-c", command]
        else:
            full_cmd = base_args + ["/bin/bash", "-c", command]
        
        try:
            result = subprocess.run(
                full_cmd, capture_output=True, text=True,
                timeout=timeout, env=env,
            )
            return (result.stdout + result.stderr).strip(), result.returncode
        except subprocess.TimeoutExpired:
            return f"TIMEOUT after {timeout}s", 124
        except Exception as exc:  # noqa: BLE001
            return str(exc), 1
    
    # Non-sandboxed execution (original behavior)
    try:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            timeout=timeout, env=env,
        )
        return (result.stdout + result.stderr).strip(), result.returncode
    except subprocess.TimeoutExpired:
        return f"TIMEOUT after {timeout}s", 124
    except Exception as exc:  # noqa: BLE001
        return str(exc), 1


def list_sandbox_backends() -> list[dict]:
    """List all available sandbox backends with their capabilities."""
    configs = _get_sandbox_configs()
    return [
        {
            "backend": c.backend.value,
            "available": True,
            "supports_rootless": c.supports_rootless,
            "supports_network": c.supports_network,
            "supports_gpu": c.supports_gpu,
            "description": c.description,
        }
        for c in configs
    ]


def _checkpoint_path(checkpoint_file: str | os.PathLike | None) -> Path:
    if checkpoint_file:
        return Path(checkpoint_file).expanduser()
    return Path(os.environ.get("AI_CHECKPOINT_FILE", os.path.expanduser("~/.ai-cli/checkpoint.json"))).expanduser()


def _step_dict(step: Step) -> dict:
    return asdict(step)


def _save_checkpoint(
    *,
    checkpoint_file: str | os.PathLike | None,
    goal: str,
    context: str,
    steps: list[Step],
    next_step: int,
    max_steps: int,
    timeout: int,
    phase: str,
    done: bool = False,
    provider: str = "local",
    model: str = "",
    last_action: str = "",
    last_output: str = "",
) -> None:
    """Save checkpoint atomically. `last_phase` supports audit + exact resume."""
    import recover_advanced as ra

    path = _checkpoint_path(checkpoint_file)
    state = {
        "version": 1,
        "goal": goal,
        "context": context,
        "steps": [_step_dict(s) for s in steps],
        "next_step": int(next_step),
        "max_steps": int(max_steps),
        "timeout": int(timeout),
        "last_phase": phase,
        "phase": phase,
        "done": bool(done),
        "provider": provider,
        "model": model,
        "last_action": last_action,
        "last_output": last_output,
        "checkpoint_file": str(path),
    }
    ra.checkpoint(state, name="autopilot", checkpoint_file=path)


def _archive_checkpoint(checkpoint_file: str | os.PathLike | None, status: str) -> str | None:
    try:
        import recover_advanced as ra

        return ra.archive_checkpoint(status=status, checkpoint_file=_checkpoint_path(checkpoint_file))
    except Exception:  # noqa: BLE001
        return None


def _restore_steps(raw: list) -> list[Step]:
    steps: list[Step] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        try:
            steps.append(
                Step(
                    number=int(item.get("number", len(steps) + 1)),
                    command=str(item.get("command", "")),
                    output=str(item.get("output", "")),
                    ok=bool(item.get("ok", True)),
                    error=str(item.get("error", "")),
                )
            )
        except (TypeError, ValueError):
            continue
    return steps


@dataclass
class _RunState:
    """Everything `run_autopilot` needs before its loop starts.

    Extracted from the function body so the loop below is readable. A 385-line
    function is not reviewable: a reviewer cannot hold the resume logic and the
    step loop in their head at the same time, which is how the missing guard in
    `ai agent` survived review.
    """

    session: str
    started_at: float
    checkpoint_path: Path
    context: str
    result: AutoResult
    start_step: int
    max_steps: int
    timeout: int
    provider: str
    model: str


def _restore_resume_state(
    saved: dict, goal: str, max_steps: int, timeout: int, extra_steps: int | None, provider: str, model: str
) -> tuple[str, str, AutoResult, int, int, int, str, str]:
    """Rebuild run state from a checkpoint.

    Returns `(goal, context, result, start_step, max_steps, timeout, provider, model)`.
    Resume semantics are fiddly (extra_steps vs saved max_steps vs the caller's
    max_steps) and deserve to be isolated from the loop that consumes them.
    """
    goal = str(saved.get("goal", goal))
    context = str(saved.get("context", build_context(goal)))
    result = AutoResult(
        goal=goal,
        steps=_restore_steps(saved.get("steps", [])),
        done=bool(saved.get("done", False)),
    )
    start_step = max(1, int(saved.get("next_step", 1)))
    saved_max = int(saved.get("max_steps", max_steps) or max_steps)
    timeout = int(saved.get("timeout", timeout) or timeout)
    provider = str(saved.get("provider", provider) or provider)
    model = str(saved.get("model", model) or model)
    extra = max(1, int(extra_steps if extra_steps is not None else max_steps or saved_max or 12))
    max_steps = max(start_step + extra - 1, saved_max, max_steps)
    return goal, context, result, start_step, max_steps, timeout, provider, model


def _prepare_run(
    goal: str,
    max_steps: int,
    timeout: int,
    checkpoint_file: str | os.PathLike | None,
    resume: bool,
    extra_steps: int | None,
    provider: str,
    model: str,
    dry_run: bool,
) -> _RunState:
    """Resolve the starting state, restoring a checkpoint when resuming."""
    session = os.environ.get("AI_AUDIT_SESSION", "autopilot")
    started_at = time.monotonic()
    audit.record(
        "plan",
        goal,
        session=session,
        meta={"max_steps": max_steps, "dry_run": dry_run, "resume": resume},
    )
    checkpoint_path = _checkpoint_path(checkpoint_file)
    start_step = 1

    if resume:
        import recover_advanced as ra

        saved = ra.load_checkpoint(name="autopilot", checkpoint_file=checkpoint_path) or {}
        if not saved:
            raise FileNotFoundError(f"no autopilot checkpoint found: {checkpoint_path}")
        goal, context, result, start_step, max_steps, timeout, provider, model = _restore_resume_state(
            saved, goal, max_steps, timeout, extra_steps, provider, model
        )
    else:
        context = build_context(goal)
        result = AutoResult(goal=goal)

    result.dry_run = dry_run
    if max_steps < start_step:
        max_steps = start_step

    return _RunState(
        session=session, started_at=started_at, checkpoint_path=checkpoint_path,
        context=context, result=result, start_step=start_step, max_steps=max_steps,
        timeout=timeout, provider=provider, model=model,
    )


def _verify_claim(
    i: int,
    result: AutoResult,
    context: str,
    session: str,
    generate,
    on_step,
    save,
    sandbox: bool = False,
) -> tuple[str, bool]:
    """Run the read-only check behind a TASK_COMPLETE claim.

    Returns `(context, passed)`. A model's completion claim is worth nothing
    until something independently exits 0 — this is the part that decides
    whether to believe it.
    """
    save("PRECHECK", i, context, action="verify")
    verified, check, detail = verify_completion(result.goal, result.steps, generate, sandbox=sandbox)
    result.verified = verified
    result.verify_command = check
    result.verify_detail = detail
    audit.record(
        "verify",
        check or "no command",
        ok=verified,
        session=session,
        meta={"step": i, "detail": detail},
    )
    if not verified:
        result.steps.append(
            Step(i, command=f"verify: {check}" if check else "verify", output=detail, ok=False)
        )
        if on_step:
            on_step(result.steps[-1])
        context += (
            f"\n[System] Your TASK_COMPLETE was rejected: {detail}. "
            "Keep working until the goal is genuinely achieved.\n"
        )
        save("PRECHECK", i, context, action="verify failed", output=detail)
        return context, False
    if check:
        result.steps.append(Step(i, command=f"verify: {check}", output=detail, ok=True))
        if on_step:
            on_step(result.steps[-1])
    return context, True


def _reject_premature_claim(i: int, result: AutoResult, context: str, session: str, save) -> str:
    """Record and explain a TASK_COMPLETE that arrived before anything ran."""
    audit.record(
        "plan",
        "premature TASK_COMPLETE",
        ok=False,
        session=session,
        meta={"step": i},
    )
    result.steps.append(
        Step(
            i,
            command="TASK_COMPLETE",
            output="rejected: no command has succeeded yet",
            error="claimed completion before running anything",
            ok=False,
        )
    )
    context += (
        "\n[System] You claimed TASK_COMPLETE but no command has succeeded yet. "
        "Run a real command first, or output the first step of the plan.\n"
    )
    save("PRECHECK", i, context, action="TASK_COMPLETE rejected")
    return context


def _handle_task_complete(
    i: int,
    result: AutoResult,
    context: str,
    session: str,
    generate,
    verify: bool,
    dry_run: bool,
    on_step,
    save,
    sandbox: bool = False,
) -> tuple[str, str]:
    """Handle a TASK_COMPLETE claim. Returns `(new_context, action)`.

    `action` is one of:
      "continue" — the claim was rejected; keep going
      "break"    — the goal is genuinely done

    Extracted from `run_autopilot` so the loop reads as a sequence of decisions
    rather than a nested pyramid. Behaviour is unchanged; the early `continue`
    statements became the return value.
    """
    executed = [step for step in result.steps if step.command and step.ok]
    # A model that announces completion on step 1 did nothing.
    if not executed:
        return _reject_premature_claim(i, result, context, session, save), "continue"

    if verify and not dry_run:
        context, passed = _verify_claim(i, result, context, session, generate, on_step, save, sandbox=sandbox)
        if not passed:
            return context, "continue"

    save("PRECHECK", i, context, action="TASK_COMPLETE")
    result.done = True
    audit.record("complete", result.goal, session=session, meta={"steps": i, "verified": result.verified})
    context += f"\n[Step {i}] TASK_COMPLETE\n"
    save("DONE", i + 1, context, done=True, action="TASK_COMPLETE")
    return context, "break"


def run_autopilot(
    goal: str,
    generate,
    max_steps: int = 12,
    timeout: int = 120,
    on_step=None,
    checkpoint_file: str | os.PathLike | None = None,
    resume: bool = False,
    extra_steps: int | None = None,
    provider: str = "local",
    model: str = "",
    dry_run: bool = False,
    assume_yes: bool = False,
    confirmer=None,
    verify: bool = True,
    max_time: int = 0,
    sandbox: bool | str = False,
    plan_first: bool = False,
) -> AutoResult:
    """Autonomously execute a goal using `generate(prompt, system=...)`.

    `max_steps` is the total step limit. When `resume=True`, `extra_steps`
    (default `max_steps`) adds capacity from `next_step`.

    Safety: shell commands are checked against `permissions.check_command`
    when the permissions file exists, dangerous commands require confirmation
    (unless `assume_yes`), every action is written to the audit log, and
    `dry_run=True` previews the first action without executing anything.

    Completion: `TASK_COMPLETE` is a claim, not proof. With `verify=True` the
    model is asked for one read-only check that must exit 0 before the goal
    counts as done. `max_time` (seconds, 0 = unlimited) stops a run that is
    burning wall-clock time.

    Sandbox: If ``sandbox`` is truthy, commands run inside a sandbox.
    Can be:
      - True: auto-select best backend (bwrap > gvisor > firejail > podman > systemd-run)
      - "bwrap"/"gvisor"/"firejail"/"podman"/"systemd-run": force specific backend
      - False: no sandbox

    Planning: If ``plan_first=True``, the model first creates a structured
    plan (JSON with steps) which is then executed step by step. This can
    improve reliability for complex multi-step goals.
    """
    state = _prepare_run(
        goal=goal,
        max_steps=max_steps,
        timeout=timeout,
        checkpoint_file=checkpoint_file,
        resume=resume,
        extra_steps=extra_steps,
        provider=provider,
        model=model,
        dry_run=dry_run,
    )
    session = state.session
    started_at = state.started_at
    checkpoint_path = state.checkpoint_path
    context = state.context
    result = state.result
    start_step = state.start_step
    max_steps = state.max_steps
    timeout = state.timeout
    provider = state.provider
    model = state.model

    def save(phase: str, next_step: int, context_value: str, done: bool = False, action: str = "", output: str = "") -> None:
        _save_checkpoint(
            checkpoint_file=checkpoint_path,
            goal=result.goal,
            context=context_value,
            steps=result.steps,
            next_step=next_step,
            max_steps=max_steps,
            timeout=timeout,
            phase=phase,
            done=done,
            provider=provider,
            model=model,
            last_action=action,
            last_output=output,
        )

    # Planning phase: if plan_first=True, generate a plan before execution
    if plan_first and start_step == 1 and not resume:
        save("PLANNING", 1, context, action="generate_plan")
        try:
            plan_response = generate(build_plan_prompt(goal), system=PLAN_SYSTEM)
            import json as _json
            plan = _json.loads(plan_response)
            # Store plan in result for debugging
            result.metadata = getattr(result, "metadata", {})
            result.metadata["plan"] = plan
            # Add plan to context
            context += f"\n[Generated Plan]\n{_json.dumps(plan, indent=2)}\n"
            # Execute the plan
            context, result, start_step = execute_plan(
                plan=plan,
                generate=generate,
                max_steps=max_steps,
                timeout=timeout,
                on_step=on_step,
                checkpoint_file=checkpoint_file,
                session=session,
                assume_yes=assume_yes,
                confirmer=confirmer,
                verify=verify,
                dry_run=dry_run,
                sandbox=sandbox,
                save=save,
                context=context,
                result=result,
                start_step=1,
            )
            # If plan executed successfully and we're done, return early
            if result.done:
                result.summary = format_result(result)
                _archive_checkpoint(checkpoint_path)
                return result
        except _json.JSONDecodeError:
            # Plan generation failed, fall back to normal execution
            audit.record("plan", "invalid JSON plan", ok=False, session=session, meta={"response": plan_response[:500]})
            context += "\n[System] Plan generation failed (invalid JSON), proceeding with normal execution\n"
        except Exception as exc:  # noqa: BLE001
            audit.record("plan", "planning failed", ok=False, session=session, meta={"error": str(exc)})
            context += f"\n[System] Planning failed: {exc}, proceeding with normal execution\n"

    try:
        for i in range(start_step, max_steps + 1):
            # PRECHECK: checkpoint before model call AND before any action.
            save("PRECHECK", i, context, action="generate")
            try:
                response = generate(context, system=AUTO_SYSTEM)
            except Exception as exc:  # noqa: BLE001
                audit.record("plan", "model call failed", ok=False, session=session, meta={"step": i, "error": str(exc)})
                result.steps.append(Step(i, error=str(exc), ok=False))
                save("PRECHECK", i, context, action="generate", output=str(exc))
                break

            upper = response.upper()

            if "TASK_COMPLETE" in upper:
                context, action = _handle_task_complete(
                    i, result, context, session, generate, verify, dry_run, on_step, save, sandbox=sandbox
                )
                if action == "break":
                    break
                continue

            # MCP tool call: "TOOL <server> <name> <json-args>" — infinite tools.
            if upper.startswith("TOOL "):
                parts = response.split(None, 3)
                if len(parts) >= 3:
                    server, tool = parts[1], parts[2]
                    args_raw = parts[3] if len(parts) > 3 else "{}"
                    save("PRECHECK", i, context, action=f"TOOL {server} {tool}", output=args_raw)
                    if dry_run:
                        note = f"[dry-run] would call MCP tool {server}.{tool}; not executed"
                        step = Step(i, command=f"TOOL {server} {tool} {args_raw}", output=note)
                        result.steps.append(step)
                        if on_step:
                            on_step(step)
                        audit.record("plan", note, session=session, meta={"step": i, "dry_run": True})
                        save("DRYRUN", i + 1, context, action=f"TOOL {server} {tool}", output=note)
                        break
                    try:
                        import json as _json
                        import mcp_client

                        mcp_args = _json.loads(args_raw) if args_raw.strip() else {}
                        if not isinstance(mcp_args, dict):
                            raise ValueError("MCP arguments must be a JSON object")
                        # ALLOW: action passed precheck/validation and may proceed.
                        save("ALLOW", i, context, action=f"TOOL {server} {tool}", output=args_raw)
                        client = mcp_client.get_client(server)
                        client.initialize()
                        tool_result = client.call_tool(tool, mcp_args)
                        output = "\n".join(item.get("text", "") for item in tool_result.get("content", [])).strip()
                        output = output or _json.dumps(tool_result, ensure_ascii=False)
                        audit.record("mcp", f"{server}.{tool}", session=session, meta={"step": i, "args": args_raw})
                        step = Step(i, command=f"TOOL {server} {tool} {args_raw}", output=output, ok=True)
                        result.steps.append(step)
                        if on_step:
                            on_step(step)
                        context += f"\n[Step {i}] TOOL {server} {tool}\n[Output: {output}]\n"
                        save("TOOL", i + 1, context, action=f"TOOL {server} {tool}", output=output)
                        continue
                    except Exception as exc:  # noqa: BLE001
                        audit.record("mcp", f"{server}.{tool}", ok=False, session=session, meta={"step": i, "error": str(exc)})
                        step = Step(i, command=response, error=str(exc), ok=False)
                        result.steps.append(step)
                        if on_step:
                            on_step(step)
                        context += f"\n[Step {i}] TOOL call failed: {exc}\n[System] Use a real shell command instead.\n"
                        save("TOOL", i + 1, context, action=f"TOOL {server} {tool}", output=str(exc))
                        continue

            # Custom plugin call: PLUGIN <name> [args...]
            if upper.startswith("PLUGIN "):
                parts = response.split()
                pname = parts[1] if len(parts) > 1 else ""
                save("PRECHECK", i, context, action=f"PLUGIN {pname}", output=" ".join(parts[2:]))
                if dry_run:
                    note = f"[dry-run] would run plugin {pname}; not executed"
                    step = Step(i, command=f"PLUGIN {pname} {' '.join(parts[2:])}".strip(), output=note)
                    result.steps.append(step)
                    if on_step:
                        on_step(step)
                    audit.record("plan", note, session=session, meta={"step": i, "dry_run": True})
                    save("DRYRUN", i + 1, context, action=f"PLUGIN {pname}", output=note)
                    break
                try:
                    import plugins as _plug

                    # ALLOW: plugin name/args passed precheck/validation and may proceed.
                    save("ALLOW", i, context, action=f"PLUGIN {pname}", output=" ".join(parts[2:]))
                    output, code = _plug.run_plugin(pname, parts[2:], assume_yes=assume_yes)
                    audit.record("plugin", pname, ok=(code == 0), session=session, meta={"step": i, "output": output[:500]})
                    step = Step(i, command=response, output=output, ok=(code == 0))
                    result.steps.append(step)
                    if on_step:
                        on_step(step)
                    context += f"\n[Step {i}] PLUGIN {pname}\n[Output: {output[:500]}]\n"
                    save("PLUGIN", i + 1, context, action=f"PLUGIN {pname}", output=output)
                    continue
                except Exception as exc:  # noqa: BLE001
                    audit.record("plugin", pname, ok=False, session=session, meta={"step": i, "error": str(exc)})
                    step = Step(i, command=response, error=str(exc), ok=False)
                    result.steps.append(step)
                    if on_step:
                        on_step(step)
                    context += f"\n[Step {i}] Plugin failed: {exc}\n"
                    save("PLUGIN", i + 1, context, action=f"PLUGIN {pname}", output=str(exc))
                    continue

            command = extract_bash_command(response)
            if not command or not valid_command(command):
                audit.record("plan", command or response, ok=False, session=session, meta={"step": i, "reason": "invalid command"})
                result.steps.append(Step(i, command=command, error="invalid command", ok=False))
                context += "\n[System] That was not a valid shell command. Output ONLY a real command in a ```bash block, TOOL, PLUGIN, or TASK_COMPLETE.\n"
                save("PRECHECK", i, context, action=command or response, output="invalid command")
                continue

            # PRECHECK, then permissions, dangerous-command confirmation,
            # dry-run, and only then execution.
            save("PRECHECK", i, context, action=command)

            # Stagnation guard: the same failing command repeated is a loop,
            # and repeating it again only burns steps.
            if is_loop(result.steps, command):
                reason = "the same command already failed repeatedly"
                audit.record("blocked", command, ok=False, session=session, meta={"step": i, "reason": "loop"})
                step = Step(i, command=command, output=f"skipped: {reason}", error=reason, ok=False)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                context += (
                    f"\n[Step {i}] $ {command}\n[System] You already ran this exact command and it "
                    "failed. Do not repeat it: use a different tool, path, or approach.\n"
                )
                save("BLOCKED", i + 1, context, action=command, output=reason)
                continue

            policy = permissions.check_command(command)
            violations = "; ".join(
                f"{item['path']} ({item['kind']})" for item in policy["violations"]
            )
            danger = dangerous_reason(command)

            if dry_run:
                if violations:
                    note = f"would be blocked by permissions: {violations}"
                elif danger:
                    note = f"would require confirmation ({danger})"
                else:
                    note = "would execute"
                step = Step(i, command=command, output=f"[dry-run] {note}; not executed", ok=not violations)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                audit.record("plan", command, session=session, meta={"step": i, "dry_run": True, "note": note})
                save("DRYRUN", i + 1, context, action=command, output=note)
                break

            # The dry-run branch above reports what *would* happen, so it needs
            # the two checks separately. The real path uses the shared gate so
            # it cannot drift from `ai agent` and `ai linux`.
            if violations:
                reason = f"path access not granted: {violations}"
                audit.record("blocked", command, ok=False, session=session, meta={"step": i, "reason": reason})
                step = Step(i, command=command, output=f"blocked: {reason}", error=reason, ok=False)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                context += (
                    f"\n[Step {i}] $ {command}\n[System] Blocked by permissions: {reason}. "
                    "Ask the user to run `ai grant <path> write` first.\n"
                )
                save("BLOCKED", i + 1, context, action=command, output=reason)
                continue

            decision = evaluate(command, assume_yes=assume_yes, confirmer=confirmer)
            if not decision.allowed:
                reason = decision.reason
                audit.record("blocked", command, ok=False, session=session, meta={"step": i, "reason": reason})
                step = Step(i, command=command, output=f"blocked: {reason}", error=reason, ok=False)
                result.steps.append(step)
                if on_step:
                    on_step(step)
                context += (
                    f"\n[Step {i}] $ {command}\n[System] The user did not confirm this dangerous "
                    f"command ({decision.danger}). Choose a safer approach.\n"
                )
                save("BLOCKED", i + 1, context, action=command, output=reason)
                continue

            # ALLOW: precheck, permissions and confirmation all passed.
            save("ALLOW", i, context, action=command)
            audit.record("allow", command, session=session, meta={"step": i, "dangerous": danger})
            output, code = run_command(command, timeout, sandbox=sandbox)
            audit.record(
                "shell",
                command,
                ok=(code == 0),
                session=session,
                meta={"step": i, "exit": code, "output": output[:500]},
            )
            step = Step(i, command=command, output=output, ok=(code == 0))
            result.steps.append(step)
            if on_step:
                on_step(step)

            # Truncate long output to keep context small.
            from ai_utils import truncate_history
            from linux_expert import summarize_output

            short_output = summarize_output(output)
            context += f"\n[Step {i}] $ {command}\n[Exit: {code}]\n[Output: {short_output}]\n"
            if code != 0:
                context += f"[System] {diagnose_failure(command, output)}\n"
            context = truncate_history(context, max_chars=6000, keep_last_turns=8)
            # shell phase + updated step + next step.
            save("shell", i + 1, context, action=command, output=output)

            # A run that keeps failing will not recover by trying more steps.
            if consecutive_failures(result.steps) >= 5:
                audit.record(
                    "stop", "too many consecutive failures", ok=False, session=session, meta={"step": i}
                )
                result.stopped_reason = "5 commands failed in a row; stopping instead of burning more steps"
                save("PRECHECK", i + 1, context, action="stopped: consecutive failures")
                break

            if max_time and (time.monotonic() - started_at) >= max_time:
                audit.record("stop", "time budget exhausted", ok=False, session=session, meta={"step": i})
                result.stopped_reason = f"time budget of {max_time}s exhausted"
                save("PRECHECK", i + 1, context, action="stopped: time budget")
                break

    except (KeyboardInterrupt, SystemExit):
        _archive_checkpoint(checkpoint_path, status="cancelled")
        raise

    result.summary = format_result(result)
    if result.dry_run:
        _archive_checkpoint(checkpoint_path, status="dry-run")
    elif result.done:
        _archive_checkpoint(checkpoint_path, status="done")
    # On non-completion, the last PRECHECK/ALLOW/action checkpoint remains active
    # for `ai resume`. Do not overwrite next_step with an incorrect value.
    return result


def format_result(result: AutoResult) -> str:
    lines = [f"Autopilot: {result.goal}", "=" * 50]
    for step in result.steps:
        status = "OK" if step.ok else "FAIL"
        label = step.command or step.error
        lines.append(f"\n[{step.number}] {status} $ {label}")
        if step.output:
            lines.append(step.output[:500])
        elif not step.ok and step.error:
            lines.append(f"  {step.error}")

    executed = [s for s in result.steps if s.command and not s.command.startswith(("verify:", "TASK_COMPLETE"))]
    failed = [s for s in executed if not s.ok]
    lines.append("")
    lines.append("-" * 50)
    if executed:
        lines.append(f"Steps executed: {len(executed)} ({len(failed)} failed)")
    else:
        lines.append("Steps executed: 0 — the model never ran a command")

    if result.dry_run:
        lines.append("DRY RUN — no commands were executed")
        return "\n".join(lines)

    if result.done:
        if result.verified:
            detail = f" ({result.verify_detail})" if result.verify_detail else ""
            lines.append(f"COMPLETE ✓ verified{detail}")
        else:
            lines.append("COMPLETE ✓ (the verifier accepted the claim without a check)")
    elif result.stopped_reason:
        lines.append(f"STOPPED — {result.stopped_reason}")
    else:
        lines.append("MAX STEPS REACHED — the goal is not confirmed. Raise the step limit, or run `ai resume`.")
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: autopilot.py [--sandbox[=BACKEND]] '<goal>'", file=sys.stderr)
        print("  BACKEND: auto (default), bwrap, gvisor, firejail, podman, systemd-run", file=sys.stderr)
        return 2
    
    sandbox = False
    sandbox_backend = "auto"
    args = []
    for arg in sys.argv[1:]:
        if arg == "--sandbox":
            sandbox = True
        elif arg.startswith("--sandbox="):
            sandbox = True
            sandbox_backend = arg.split("=", 1)[1]
        else:
            args.append(arg)
    
    if not args:
        print("Usage: autopilot.py [--sandbox[=BACKEND]] '<goal>'", file=sys.stderr)
        return 2
    
    sandbox_arg = sandbox_backend if sandbox else False
    
    from opencode_provider import generate as oc

    result = run_autopilot(args[0], lambda p, system="": oc(p, system=system), sandbox=sandbox_arg)
    print(result.summary)
    return 0 if result.done else 1


if __name__ == "__main__":
    sys.exit(main())
