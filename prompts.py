"""Reusable prompt templates for ai-cli.

Templates are small text files in ~/.local/share/ai-cli/prompts/ with
{{variable}} placeholders. Use `ai prompt save/run/list`.

Example:
    ai prompt save explain "Explain {{topic}} in {{lang}}"
    ai prompt run explain topic=TCP lang=Persian
"""

import os
import re
from pathlib import Path
from typing import Any

PROMPT_DIR = Path(
    os.environ.get(
        "AI_PROMPT_DIR",
        os.path.expanduser("~/.local/share/ai-cli/prompts"),
    )
)

PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def prompt_path(name: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name)[:60]
    return PROMPT_DIR / f"{safe}.txt"


def save_prompt(name: str, template: str) -> str:
    path = prompt_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(template, encoding="utf-8")
    return str(path)


def load_prompt(name: str) -> str | None:
    path = prompt_path(name)
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def list_prompts() -> list[dict[str, str]]:
    if not PROMPT_DIR.exists():
        return []
    out: list[dict[str, str]] = []
    for path in sorted(PROMPT_DIR.glob("*.txt")):
        try:
            out.append({"name": path.stem, "template": path.read_text(encoding="utf-8")})
        except OSError:
            continue
    return out


def delete_prompt(name: str) -> bool:
    path = prompt_path(name)
    if path.exists():
        path.unlink()
        return True
    return False


def render(template: str, variables: dict[str, Any]) -> str:
    """Replace {{var}} placeholders with values, leaving unknown ones intact."""
    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        return str(variables.get(key, match.group(0)))
    return PLACEHOLDER.sub(repl, template)
