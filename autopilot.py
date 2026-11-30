"""Autopilot for ai-cli — fully autonomous task execution.

Give it a goal in plain language. Autopilot:
  1. Plans the steps
  2. Executes each step (shell commands / MCP tools / model calls)
  3. Observes real output
  4. Self-corrects on failure
  5. Verifies and reports — no manual command typing required

Usage: ai auto "install nginx and verify it runs"
"""

import subprocess
import sys
from dataclasses import dataclass, field

from ai_utils import extract_bash_command

AUTO_SYSTEM = """You are an autonomous Linux agent. Complete the user's goal with NO user interaction.
Reply with ONLY one of:
- ```bash\n<single real shell command>\n```   (a command to execute)
- TOOL <mcp-server> <tool-name> <json-args>   (call an MCP tool — infinite tools)
- TASK_COMPLETE                              (when the goal is fully achieved)
You will receive real [Output] after each command. Use it to decide the next step.
Prefer standard POSIX tools. Combine discovery steps. Never ask the user questions.
NEVER write prose or questions as a command. Only real executable commands or TOOL calls."""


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


def run_autopilot(
    goal: str,
    generate,
    max_steps: int = 12,
    timeout: int = 120,
    on_step=None,
) -> AutoResult:
    """Autonomously execute a goal using `generate(prompt, system=...)`."""
    result = AutoResult(goal=goal)
    context = build_context(goal)

    for i in range(1, max_steps + 1):
        try:
            response = generate(context, system=AUTO_SYSTEM)
        except Exception as exc:  # noqa: BLE001
            result.steps.append(Step(i, error=str(exc), ok=False))
            break

        if "TASK_COMPLETE" in response.upper():
            result.done = True
            break

        # MCP tool call: "TOOL <server> <name> <json-args>" — infinite tools.
        upper = response.upper()
        if upper.startswith("TOOL "):
            parts = response.split(None, 3)
            if len(parts) >= 3:
                server, tool = parts[1], parts[2]
                args_raw = parts[3] if len(parts) > 3 else "{}"
                try:
                    import json as _json
                    import mcp_client
                    mcp_args = _json.loads(args_raw) if args_raw.strip() else {}
                    client = mcp_client.get_client(server)
                    client.initialize()
                    tool_result = client.call_tool(tool, mcp_args)
                    output = "\n".join(
                        item.get("text", "")
                        for item in tool_result.get("content", [])
                    ).strip()
                    output = output or _json.dumps(tool_result, ensure_ascii=False)
                    step = Step(i, command=f"TOOL {server} {tool} {args_raw}", output=output, ok=True)
                    result.steps.append(step)
                    if on_step:
                        on_step(step)
                    context += f"\n[Step {i}] TOOL {server} {tool}\n[Output: {output}]\n"
                    continue
                except Exception as exc:  # noqa: BLE001
                    step = Step(i, command=response, error=str(exc), ok=False)
                    result.steps.append(step)
                    if on_step:
                        on_step(step)
                    context += f"\n[Step {i}] TOOL call failed: {exc}\n[System] Use a real shell command instead.\n"
                    continue

        if response.upper().startswith("PLUGIN "):
            parts = response.split()
            pname = parts[1] if len(parts) > 1 else ""
            try:
                import plugins as _plug
                output, code = _plug.run_plugin(pname, parts[2:])
                result.steps.append(Step(i, command=response, output=output, ok=(code == 0)))
                context += f"\n[Step {i}] PLUGIN {pname}\n[Output: {output[:500]}]\n"
                continue
            except Exception:
                pass

        command = extract_bash_command(response)
        if not command or not valid_command(command):
            result.steps.append(Step(i, command=command, error="invalid command", ok=False))
            context += "\n[System] That was not a valid shell command. Output ONLY a real command in a ```bash block, or TASK_COMPLETE.\n"
            continue

        output, code = run_command(command, timeout)
        step = Step(i, command=command, output=output, ok=(code == 0))
        result.steps.append(step)
        if on_step:
            on_step(step)

        # Truncate long output to keep the context small.
        from ai_utils import truncate_history
        from linux_expert import summarize_output
        short_output = summarize_output(output)
        context += (
            f"\n[Step {i}] $ {command}\n"
            f"[Exit: {code}]\n[Output: {short_output}]\n"
        )
        if code != 0:
            context += "[System] Command failed. Diagnose and try a corrected command.\n"
        context = truncate_history(context, max_chars=6000, keep_last_turns=8)

    result.summary = format_result(result)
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
