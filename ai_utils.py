"""Pure helper functions for ai-cli.

This module has no heavy dependencies so it can be unit-tested without
installing torch / transformers.
"""

import re

# Lines that introduce an explanation instead of a command.
_PROSE_PREFIXES = (
    "certainly", "sure", "here", "the ", "this ", "note", "explanation",
    "to ", "you ", "i ", "we ", "first", "then", "run", "use ", "output",
    "it ", "in ", "if ",
)


def build_full_prompt(prompt: str, history: str = "") -> str:
    """Combine a prompt with optional conversation history."""
    if history and history.strip():
        return f"{history}User: {prompt}\nAssistant:"
    return prompt


def history_messages(history: str) -> list[dict[str, str]]:
    """Turn a saved "User:/Assistant:" transcript into chat messages.

    Anything that does not match a known role marker is ignored, so a corrupt
    session file degrades to "no history" instead of a broken prompt.
    """
    messages: list[dict[str, str]] = []
    if not history or not history.strip():
        return messages
    role = None
    buffer: list[str] = []
    for line in history.splitlines():
        lowered = line.lower()
        if lowered.startswith("user:"):
            if role == "assistant" and buffer:
                messages.append({"role": "assistant", "content": "\n".join(buffer).strip()})
            elif role == "user" and buffer:
                messages.append({"role": "user", "content": "\n".join(buffer).strip()})
            role, buffer = "user", [line.split(":", 1)[1].strip()]
        elif lowered.startswith("assistant:"):
            if role == "user" and buffer:
                messages.append({"role": "user", "content": "\n".join(buffer).strip()})
            role, buffer = "assistant", [line.split(":", 1)[1].strip()]
        elif role is not None:
            buffer.append(line)
    if role and buffer:
        messages.append({"role": role, "content": "\n".join(buffer).strip()})
    return [m for m in messages if m["content"]]


def _trim_trailing_prose(line: str) -> str:
    """Cut an explanation glued onto the end of a single command line.

    A model may emit "sudo reboot Now that your system is about to be
    restarted" inside one fence. Only a *sentence-like run* at the end is
    removed: the capitalised word must be followed by at least three more
    words, which keeps real arguments such as "grep -r Error /var/log".
    Quoted strings, operators and variables are never touched.
    """
    if any(ch in line for ch in (";", "|", "&", ">", "<", '"', "'", "`", "$", "\\")):
        return line
    words = line.split(" ")
    if len(words) < 6:
        return line
    for idx in range(1, len(words) - 3):
        word = words[idx]
        if word[:1].isupper() and word[1:].islower() and words[idx + 1][:1].islower():
            return " ".join(words[:idx])
    return line


def extract_bash_command(text: str) -> str:
    """Extract a single bash command from model output.

    Order: fenced block -> line starting with '$ ' -> plausible command line
    -> last non-empty line. Never returns the surrounding prose.
    """
    if not text:
        return ""
    match = re.search(r"```(?:bash|sh|shell|zsh)?[ \t]*\r?\n?(.*?)```", text, re.DOTALL)
    if match:
        block = match.group(1).strip()
        # Drop trailing shell prompt markers that models like to add.
        lines = [line[2:] if line.startswith("$ ") else line for line in block.splitlines()]
        lines = [line for line in lines if line.strip()]
        if not lines:
            return ""
        # Models often put a sentence after the command inside the same fence
        # ("sudo reboot Now that your system..."). Keep only the command: an
        # earlier command line wins over trailing prose, and a command line
        # with an inline explanation is cut back to the command itself.
        if len(lines) > 1:
            for line in lines:
                if not line.lstrip().lower().startswith(_PROSE_PREFIXES):
                    return line.strip()
        return _trim_trailing_prose(lines[0]).strip()

    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines:
        return ""

    for line in lines:
        if line.startswith("$ "):
            return line[2:].strip()

    for line in lines:
        tokens = line.split()
        first = tokens[0] if tokens else ""
        if not re.fullmatch(r"[a-zA-Z0-9_./-]+", first):
            continue
        if line.lower().startswith(_PROSE_PREFIXES):
            continue
        # A shell command rarely contains sentence punctuation.
        if line.count(".") > 2 or line.endswith(("?", "!")):
            continue
        if len(line) < 300:
            return line

    return lines[-1].strip()


def command_only_prompt(task: str) -> str:
    """Build a prompt that asks the model for a plain shell command only."""
    return (
        "Output only a valid bash shell command as plain text "
        "(no explanation, no markdown, no quotes around it) "
        "that accomplishes this task: " + task
    )


def command_only_messages() -> list[dict[str, str]]:
    """Chat-style guard rails for `--command-only` mode."""
    return [
        {
            "role": "system",
            "content": (
                "You convert a task into ONE bash command. Reply with a single "
                "```bash fenced block and nothing else. No explanation, no "
                "comments unless the command needs one."
            ),
        }
    ]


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
    trimmed = "".join(lines[-(keep_last_turns * 2 + 8):])
    if len(trimmed) > max_chars:
        trimmed = trimmed[-max_chars:]
    return trimmed


def compose_prompt(prompt: str, system: str = "", history: str = "", command_only: bool = False) -> str:
    """Compose a flat prompt from all parts without duplicating role markers.

    Kept for code that still wants a single string; the engine renders real
    chat messages via `apply_chat_template` instead.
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
