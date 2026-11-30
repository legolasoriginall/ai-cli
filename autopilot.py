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
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ai_utils import extract_bash_command

AUTO_SYSTEM = """You are an autonomous Linux agent. Complete the user's goal with NO user interaction.
Reply with ONLY one of:
- ```bash\n<single real shell command>\n```   (a command to execute)
- TOOL <mcp-server> <tool-name> <json-args>   (call an MCP tool — infinite tools)
- PLUGIN <name> [args...]                     (call a custom tool plugin)
- TASK_COMPLETE                              (when the goal is fully achieved)
You will receive real [Output] after each command. Use it to decide the next step.
Prefer standard POSIX tools. Combine discovery steps. Never ask the user questions.
NEVER write prose or questions as a command. Only real executable commands, TOOL/PLUGIN calls, or TASK_COMPLETE."""


def valid_command(command: str) -> bool:
    """Reject prose / questions that the model might emit as a 'command'."""
    if not command or len(command) > 500:
        return False
    first = command.split()[0] if command.split() else ""
    if not first:
        return False
    # A real command starts with an executable name (no spaces/punctuation).
    if not __import__("re").fullmatch(r"[a-zA-Z0-9_./-]+", first):
        return False
    lowered = command.lower()
    if lowered.startswith(("show me", "for your", "here is", "the output", "i need", "please", "you should")):
        return False
    if "?" in command and not command.startswith(("grep", "echo", "printf")):
        return False
    return True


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


def run_command(command: str, timeout: int = 120) -> tuple[str, int]:
    """Run a shell command and return (output, exit_code)."""
    try:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True, timeout=timeout
        )
        return (result.stdout + result.stderr).strip(), result.returncode
    except subprocess.TimeoutExpired:
        return f"TIMEOUT after {timeout}s", 124
    except Exception as exc:  # noqa: BLE001
        return str(exc), 1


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
) -> AutoResult:
    """Autonomously execute a goal using `generate(prompt, system=...)`.

    `max_steps` is the total step limit. When `resume=True`, `extra_steps`
    (default `max_steps`) adds capacity from `next_step`.
    """
    checkpoint_path = _checkpoint_path(checkpoint_file)
    saved: dict = {}
    start_step = 1

    if resume:
        import recover_advanced as ra

        saved = ra.load_checkpoint(name="autopilot", checkpoint_file=checkpoint_path) or {}
        if not saved:
            raise FileNotFoundError(f"no autopilot checkpoint found: {checkpoint_path}")
        goal = str(saved.get("goal", goal))
        context = str(saved.get("context", build_context(goal)))
        result = AutoResult(goal=goal, steps=_restore_steps(saved.get("steps", [])), done=bool(saved.get("done", False)))
        start_step = max(1, int(saved.get("next_step", 1)))
        saved_max = int(saved.get("max_steps", max_steps) or max_steps)
        timeout = int(saved.get("timeout", timeout) or timeout)
        provider = str(saved.get("provider", provider) or provider)
        model = str(saved.get("model", model) or model)
        extra = max(1, int(extra_steps if extra_steps is not None else max_steps or saved_max or 12))
        max_steps = max(start_step + extra - 1, saved_max, max_steps)
    else:
        context = build_context(goal)
        result = AutoResult(goal=goal)

    if max_steps < start_step:
        max_steps = start_step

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

    try:
        for i in range(start_step, max_steps + 1):
            # PRECHECK: checkpoint before model call AND before any action.
            save("PRECHECK", i, context, action="generate")
            try:
                response = generate(context, system=AUTO_SYSTEM)
            except Exception as exc:  # noqa: BLE001
                result.steps.append(Step(i, error=str(exc), ok=False))
                save("PRECHECK", i, context, action="generate", output=str(exc))
                break

            upper = response.upper()

            if "TASK_COMPLETE" in upper:
                save("PRECHECK", i, context, action="TASK_COMPLETE")
                result.done = True
                context += f"\n[Step {i}] TASK_COMPLETE\n"
                save("DONE", i + 1, context, done=True, action="TASK_COMPLETE")
                break

            # MCP tool call: "TOOL <server> <name> <json-args>" — infinite tools.
            if upper.startswith("TOOL "):
                parts = response.split(None, 3)
                if len(parts) >= 3:
                    server, tool = parts[1], parts[2]
                    args_raw = parts[3] if len(parts) > 3 else "{}"
                    save("PRECHECK", i, context, action=f"TOOL {server} {tool}", output=args_raw)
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
                        step = Step(i, command=f"TOOL {server} {tool} {args_raw}", output=output, ok=True)
                        result.steps.append(step)
                        if on_step:
                            on_step(step)
                        context += f"\n[Step {i}] TOOL {server} {tool}\n[Output: {output}]\n"
                        save("TOOL", i + 1, context, action=f"TOOL {server} {tool}", output=output)
                        continue
                    except Exception as exc:  # noqa: BLE001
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
                try:
                    import plugins as _plug

                    # ALLOW: plugin name/args passed precheck/validation and may proceed.
                    save("ALLOW", i, context, action=f"PLUGIN {pname}", output=" ".join(parts[2:]))
                    output, code = _plug.run_plugin(pname, parts[2:])
                    step = Step(i, command=response, output=output, ok=(code == 0))
                    result.steps.append(step)
                    if on_step:
                        on_step(step)
                    context += f"\n[Step {i}] PLUGIN {pname}\n[Output: {output[:500]}]\n"
                    save("PLUGIN", i + 1, context, action=f"PLUGIN {pname}", output=output)
                    continue
                except Exception as exc:  # noqa: BLE001
                    step = Step(i, command=response, error=str(exc), ok=False)
                    result.steps.append(step)
                    if on_step:
                        on_step(step)
                    context += f"\n[Step {i}] Plugin failed: {exc}\n"
                    save("PLUGIN", i + 1, context, action=f"PLUGIN {pname}", output=str(exc))
                    continue

            command = extract_bash_command(response)
            if not command or not valid_command(command):
                result.steps.append(Step(i, command=command, error="invalid command", ok=False))
                context += "\n[System] That was not a valid shell command. Output ONLY a real command in a ```bash block, TOOL, PLUGIN, or TASK_COMPLETE.\n"
                save("PRECHECK", i, context, action=command or response, output="invalid command")
                continue

            # PRECHECK + ALLOW before every shell action.
            save("PRECHECK", i, context, action=command)
            save("ALLOW", i, context, action=command)
            output, code = run_command(command, timeout)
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
                context += "[System] Command failed. Diagnose and try a corrected command.\n"
            context = truncate_history(context, max_chars=6000, keep_last_turns=8)
            # shell phase + updated step + next step.
            save("shell", i + 1, context, action=command, output=output)

    except (KeyboardInterrupt, SystemExit):
        _archive_checkpoint(checkpoint_path, status="cancelled")
        raise

    result.summary = format_result(result)
    if result.done:
        _archive_checkpoint(checkpoint_path, status="done")
    # On non-completion, the last PRECHECK/ALLOW/action checkpoint remains active
    # for `ai resume`. Do not overwrite next_step with an incorrect value.
    return result


def format_result(result: AutoResult) -> str:
    lines = [f"Autopilot: {result.goal}", "=" * 50]
    for step in result.steps:
        status = "OK" if step.ok else "FAIL"
        lines.append(f"\n[{step.number}] {status} $ {step.command or step.error}")
        if step.output:
            lines.append(step.output[:500])
    lines.append("\n" + ("COMPLETE ✓" if result.done else "MAX STEPS REACHED"))
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: autopilot.py '<goal>'", file=sys.stderr)
        return 2
    from opencode_provider import generate as oc

    result = run_autopilot(sys.argv[1], lambda p, system="": oc(p, system=system))
    print(result.summary)
    return 0 if result.done else 1


if __name__ == "__main__":
    sys.exit(main())
