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

    Prefers a fenced ```bash block; falls back to the last non-empty line.
    """
    match = re.search(r"```(?:bash)?[ \t]*\r?\n(.*?)```", text, re.S)
    if match:
        return match.group(1).strip()
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    return lines[-1].strip() if lines else text.strip()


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


def compose_prompt(prompt: str, system: str = "", history: str = "", command_only: bool = False) -> str:
    """Compose the final prompt from all parts without duplicating role markers.

    Order: System -> conversation history -> current user turn -> Assistant.
    This is the single source of truth used by both the engine and the server.
    """
    if command_only:
        prompt = command_only_prompt(prompt)
    if history and history.strip():
        result = f"{history}User: {prompt}\nAssistant:"
    else:
        result = prompt
    if system and system.strip():
        result = f"System: {system.strip()}\n{result}"
    return result
