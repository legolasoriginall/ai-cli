"""Pure helper functions for ai-cli.

This module has no heavy dependencies so it can be unit-tested without
installing torch / transformers.
"""

import re


def build_full_prompt(prompt: str, history: str = "") -> str:
    """Combine a prompt with optional conversation history."""
    if history and history.strip():
        return f"{history}User: {prompt}\nAssistant:"
    return prompt


def extract_bash_command(text: str) -> str:
    """Extract a single bash command from model output.

    Order: fenced block -> line starting with '$ ' -> shortest plausible
    command line -> last non-empty line.
    """
    match = re.search(r"```(?:bash)?[ \t]*\r?\n(.*?)```", text, re.DOTALL)
    if match:
        return match.group(1).strip()

    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines:
        return text.strip()

    # Prefer a line explicitly marked as a command.
    for line in lines:
        if line.startswith("$ "):
            return line[2:].strip()

    # Prefer a short line that looks like an actual command.
    for line in lines:
        first = line.split()[0] if line.split() else ""
        if re.fullmatch(r"[a-zA-Z0-9_./-]+", first) and len(line) < 300:
            if not line.lower().startswith(("certainly", "here", "the ", "this ", "note", "explanation")):
                return line

    return lines[-1].strip()


def command_only_prompt(task: str) -> str:
    """Build a prompt that asks the model for a plain shell command only."""
    return (
        "Output only a valid bash shell command as plain text "
        "(no explanation, no markdown, no quotes around it) "
        "that accomplishes this task: " + task
    )


def wrap_system_prompt(system: str, prompt: str) -> str:
    """Prepend a system instruction to a prompt."""
    if not system or not system.strip():
        return prompt
    return f"System: {system.strip()}\nUser: {prompt}\nAssistant:"


def truncate_history(history: str, max_chars: int = 8000, keep_last_turns: int = 6) -> str:
    """Keep a conversation history inside the model's context window.

    Keeps the most recent `keep_last_turns` turns and trims to `max_chars`,
    preserving whole lines so the model sees coherent turns.
    """
    if len(history) <= max_chars:
        return history
    lines = history.splitlines(keepends=True)
    # Keep recent lines, then trim leading text until it fits.
    trimmed = "".join(lines[-(keep_last_turns * 2 + 8):])
    if len(trimmed) > max_chars:
        trimmed = trimmed[-max_chars:]
    return trimmed


def compose_prompt(prompt: str, system: str = "", history: str = "", command_only: bool = False) -> str:
    """Compose the final prompt from all parts without duplicating role markers.

    Order: System -> conversation history -> current user turn -> Assistant.
    This is the single source of truth used by both the engine and the server.
    """
    if command_only:
        prompt = command_only_prompt(prompt)
    if history and history.strip():
        result = f"{truncate_history(history)}User: {prompt}\nAssistant:"
    else:
        result = prompt
    if system and system.strip():
        result = f"System: {system.strip()}\n{result}"
    return result
