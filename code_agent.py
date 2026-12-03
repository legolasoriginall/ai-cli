"""Claude Code-style interactive coding agent for ai-cli.

`ai code` opens a REPL where you describe a task in plain language and the
model inspects the project with small tool calls (read, list, bash, write,
edit). Every tool result is fed back to the model, so it can correct itself.

Design rules kept deliberately tight:
  - no torch import (works with the lite installer and free cloud models);
  - command execution is delegated to autopilot (permission gate + audit);
  - file edits are backed up through recover before anything is written;
  - paths outside the project need an explicit `ai grant <path> <kind>`;
  - secrets are never printed back by this module.

The model produces fenced blocks; see CODE_SYSTEM for the exact protocol.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import audit
import permissions
import recover
from autopilot import evaluate, run_command
from session import load_session, save_session

CODE_SYSTEM = """You are an AI coding assistant working inside a terminal project.
Answer briefly and use tools when you need to inspect or change files.

A tool call is a fenced block whose language tag is the tool name:
```read
relative/path/to/file.py
```
```list
relative/directory
```
```bash
python3 -m pytest -q
```
```write
relative/path/to/file.py
---
full new file content
```
```edit
relative/path/to/file.py
---
exact text to find
---
replacement text
```

Workflow (inspired by AlphaCode): understand -> act -> observe -> verify.
Keep changes small and scoped. After changing files, run the relevant tests
with bash and read their real output before claiming success. If a check
fails, fix the cause and re-run it. Review your own diff with `git diff --stat`
when the project is a git repo.

End with a short report containing three lines:
  Changed: <what you changed>
  Verified: <commands you ran and their real result>
  Remaining: <anything not done, or "none">

Rules:
- Use paths relative to the project directory; never absolute paths.
- Read a file before editing it. Never invent file contents.
- Use bash for checks or clearly safe commands. Destructive commands require
  user confirmation and are blocked without it.
- Never print API keys, tokens, passwords or other credentials.
- Plain prose with no tool block is treated as your final answer.
"""

HELP = """Commands:
  /help                 show this list
  /model <id>           change model for this session
  /provider <name>      change provider (local|opencode|blockrun)
  /cwd <path>           change the project directory
  /yes                  toggle automatic approval of dangerous commands
  /grant <path> [kind]  allow read|write outside the project
  /diff                 review changes (git diff --stat, then git diff)
  /compact              shrink the conversation to the last few turns
  /clear                clear the conversation history
  /resume <name>        load a saved session
  /exit                 save and quit (Ctrl+D works too)
"""

TOOL_KINDS = {"read", "list", "bash", "write", "edit"}
_BLOCK = re.compile(r"```([A-Za-z]+)[ \t]*\r?\n(.*?)```", re.DOTALL)
MAX_OUTPUT = 4000
MAX_LINES = 300


@dataclass
class ToolCall:
    kind: str
    body: str


@dataclass
class State:
    model: str
    provider: str
    cwd: Path
    yes: bool = False
    session: str = "code"
    history: str = ""


def parse_tool_calls(text: str) -> tuple[str, list[ToolCall]]:
    """Split model text into prose and recognised tool blocks."""
    calls: list[ToolCall] = []
    prose: list[str] = []
    pos = 0
    for match in _BLOCK.finditer(text or ""):
        prose.append(text[pos:match.start()])
        kind = match.group(1).lower()
        if kind in TOOL_KINDS:
            calls.append(ToolCall(kind, match.group(2).strip("\n")))
        else:
            prose.append(match.group(0))
        pos = match.end()
    prose.append(text[pos:] if text else "")
    return "\n".join(p.strip() for p in prose if p.strip()).strip(), calls


def resolve_path(state: State, raw: str, kind: str) -> Path:
    """Resolve a model-supplied path inside the project, or require a grant."""
    raw = (raw or "").strip().strip('"`')
    if not raw:
        raise ValueError("empty path")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = state.cwd / path
    path = path.resolve()
    try:
        path.relative_to(state.cwd)
    except ValueError:
        if not permissions.is_granted(str(path), kind):
            raise ValueError(f"outside project; allow it with: ai grant {path} {kind}")
    return path


def first_line(body: str) -> str:
    return body.splitlines()[0].strip() if body else ""


def rest_after_header(body: str) -> str:
    parts = body.split("\n---\n", 1)
    return parts[1] if len(parts) > 1 else ""


def tool_read(state: State, body: str) -> str:
    path = resolve_path(state, first_line(body), "read")
    if not permissions.os_access(path):
        raise ValueError(f"not readable: {path}")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    shown = [f"{i:>4} {line}" for i, line in enumerate(lines[:MAX_LINES], 1)]
    if len(lines) > MAX_LINES:
        shown.append(f"... {len(lines) - MAX_LINES} more lines")
    return "\n".join(shown) or "(empty file)"


def tool_list(state: State, body: str) -> str:
    path = resolve_path(state, first_line(body) or ".", "read")
    if not path.is_dir():
        raise ValueError(f"not a directory: {path}")
    entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    return "\n".join(f"{'d' if e.is_dir() else 'f'}  {e.name}" for e in entries[:MAX_LINES])


def tool_bash(state: State, command: str) -> str:
    command = command.strip()
    decision = evaluate(command, assume_yes=state.yes)
    if not decision.allowed:
        audit.record("blocked", command, ok=False, meta={"reason": decision.reason, "source": "code"})
        return f"blocked: {decision.reason}"
    output, code = run_command(command)
    audit.record("shell", command, ok=(code == 0), meta={"exit": code, "source": "code"})
    return f"{output}\n[exit {code}]" if output else f"[exit {code}]"


def tool_write(state: State, body: str) -> str:
    path = resolve_path(state, first_line(body), "write")
    content = rest_after_header(body)
    if path.exists():
        recover.protect(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return f"Wrote {len(content.encode('utf-8'))} bytes to {path} (backup saved)"


def tool_edit(state: State, body: str) -> str:
    parts = body.split("\n---\n", 2)
    if len(parts) != 3:
        raise ValueError("edit needs: path --- old text --- new text")
    path = resolve_path(state, first_line(parts[0]), "write")
    old, new = parts[1], parts[2]
    text = path.read_text(encoding="utf-8", errors="replace")
    if old not in text:
        raise ValueError("old text not found; read the file again")
    recover.protect(str(path))
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"Edited {path} (backup saved)"


def execute(state: State, call: ToolCall) -> str:
    """Run one tool call. Errors are returned as text so the model can retry."""
    try:
        if call.kind == "bash":
            return tool_bash(state, call.body)
        if call.kind == "list":
            return tool_list(state, call.body)
        if call.kind == "read":
            return tool_read(state, call.body)
        if call.kind == "write":
            return tool_write(state, call.body)
        if call.kind == "edit":
            return tool_edit(state, call.body)
    except (ValueError, OSError, RuntimeError) as exc:
        return f"error: {exc}"
    return "error: unknown tool"


def show_call(output, call: ToolCall) -> None:
    label = {"read": "Read", "list": "List", "bash": "Bash", "write": "Write", "edit": "Edit"}
    detail = call.body.splitlines()[0] if call.body and call.kind != "bash" else call.body.strip()
    output(f"  {label.get(call.kind, call.kind)}({detail[:100]})")


def show_result(output, text: str) -> None:
    lines = text.splitlines()
    for line in lines[:40]:
        output("    " + line)
    if len(lines) > 40:
        output(f"    ... {len(lines) - 40} more lines")


def ask(state: State, generate, prompt: str, system: str) -> str:
    payload = {
        "prompt": prompt,
        "system": system,
        "history": "",
        "command_only": False,
        "max_new_tokens": 600,
        "temperature": 0.3,
        "top_p": 0.95,
        "model": state.model,
        "provider": state.provider,
        "session": "",
        "failover": True,
    }
    return generate(payload)


def show_diff(state: State, output) -> None:
    """Read-only diff review; never modifies the project or asks for approval."""
    import shlex

    cwd = shlex.quote(str(state.cwd))
    for command in ("git diff --stat", "git diff"):
        text, code = run_command(f"git -C {cwd} {command}")
        if code != 0:
            output("  Not a git repository (or git unavailable).")
            return
        if text.strip():
            show_result(output, text)


def compact_history(history: str, keep: int = 2000) -> str:
    """Keep the tail of a long transcript so a long session stays usable."""
    if len(history) <= keep:
        return history
    return f"[... {len(history) - keep} earlier characters compacted ...]\n" + history[-keep:]


def run_turn(state: State, generate, goal: str, output, max_iter: int) -> None:
    """One agentic turn: alternate model replies and tool results."""
    context = f"Project directory: {state.cwd}\nTask: {goal}"
    for _ in range(max_iter):
        try:
            reply = ask(state, generate, context, CODE_SYSTEM)
        except Exception as exc:  # noqa: BLE001 - report model errors, do not crash the REPL
            output(f"  model error: {exc}")
            return
        prose, calls = parse_tool_calls(reply)
        if not calls:
            output("\n" + (prose or "(no answer)"))
            state.history += f"User: {goal}\nAssistant: {prose}\n"
            return
        context += f"\n\nAssistant: {reply}"
        for call in calls:
            show_call(output, call)
            result = execute(state, call)
            show_result(output, result)
            context += f"\n[{call.kind} result]\n{result[:MAX_OUTPUT]}"


def apply_slash(line: str, state: State, output) -> str:
    """Handle a slash command. Returns 'exit' to quit, 'ok' when handled."""
    parts = line.split()
    cmd = parts[0].lower() if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    if cmd in ("/exit", "/quit"):
        return "exit"
    if cmd == "/help":
        output(HELP)
    elif cmd == "/diff":
        show_diff(state, output)
    elif cmd == "/compact":
        before = len(state.history)
        state.history = compact_history(state.history)
        output(f"  Compacted history: {before} -> {len(state.history)} chars.")
    elif cmd == "/clear":
        state.history = ""
        output("  History cleared.")
    elif cmd == "/model" and arg:
        state.model = arg
        output(f"  Model: {arg}")
    elif cmd == "/provider" and arg:
        state.provider = arg
        output(f"  Provider: {arg}")
    elif cmd == "/cwd" and arg:
        path = Path(arg).expanduser().resolve()
        if path.is_dir():
            state.cwd = path
            output(f"  Directory: {path}")
        else:
            output(f"  Not a directory: {path}")
    elif cmd == "/yes":
        state.yes = not state.yes
        output(f"  Dangerous-command approval: {'on' if state.yes else 'off'}")
    elif cmd == "/grant" and arg:
        kind = parts[2] if len(parts) > 2 else "read"
        result = permissions.grant(arg, kind)
        output(f"  Grant: {result.get('path', arg)} ({kind})")
    elif cmd == "/resume" and arg:
        data = load_session(arg)
        if data:
            state.history = data.get("history", "")
            state.session = arg
            output(f"  Resumed '{arg}'.")
        else:
            output(f"  No session named '{arg}'.")
    else:
        output(f"  Unknown command: {cmd}. Type /help.")
    return "ok"


def banner(state: State) -> None:
    output_banner = (
        "╭─ ai code ───────────────────────────────────\n"
        f"│ model  {state.model}\n"
        f"│ dir    {state.cwd}\n"
        "│ /help for commands  ·  /exit to quit\n"
        "╰─────────────────────────────────────────────"
    )
    print(output_banner)


def build_generator(helper: str, python: str):
    """Return a generate(payload) callable backed by ai_helper.py generate."""
    def generate(payload: dict) -> str:
        result = subprocess.run(
            [python, helper, "generate", json.dumps(payload, ensure_ascii=False)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not result.stdout.strip():
            raise RuntimeError(result.stderr.strip() or "model returned no answer")
        return result.stdout.strip()
    return generate


def load_resume(state: State, resume: str, output) -> None:
    """Load a saved session into the state, or say it was not found."""
    if not resume:
        return
    data = load_session(resume)
    if not data:
        output(f"  No saved session named '{resume}' — starting fresh.")
        return
    state.history = data.get("history", "")
    state.session = resume
    meta = data.get("metadata", {})
    if meta.get("model"):
        state.model = meta["model"]


def run_code_agent(
    generate,
    *,
    task: str = "",
    model: str = "",
    provider: str = "",
    yes: bool = False,
    max_iter: int = 12,
    input_fn=None,
    output=print,
    interactive: bool | None = None,
    cwd: Path | None = None,
    resume: str = "",
) -> int:
    """Entry point. One-shot with a task or piped stdin; REPL on a TTY."""
    state = State(model=model, provider=provider, cwd=Path(cwd or Path.cwd()), yes=yes)
    load_resume(state, resume, output)
    if task:
        run_turn(state, generate, task, output, max_iter)
        return 0
    is_tty = sys.stdin.isatty() if interactive is None else interactive
    if not is_tty:
        run_turn(state, generate, sys.stdin.read().strip(), output, max_iter)
        return 0
    banner(state)
    read = input_fn or input
    while True:
        try:
            line = read("❯ ").strip()
        except (EOFError, KeyboardInterrupt):
            output("")
            break
        if not line:
            continue
        if line.startswith("/"):
            if apply_slash(line, state, output) == "exit":
                break
            continue
        run_turn(state, generate, line, output, max_iter)
    path = save_session(state.session, state.history, {"model": state.model, "cwd": str(state.cwd)})
    output(f"Session saved: {path} (resume with: ai code /resume {state.session})")
    return 0
