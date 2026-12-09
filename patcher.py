"""Unified apply_patch parser/applier, inspired by AlphaCode's ``apply_patch``.

The model sends a patch fenced block::

    *** Begin Patch
    *** Update File: path
    @@
    -old line
    +new line
    *** Add File: new.py
    +print("hi")
    *** Delete File: old.py
    *** End Patch

This module only *parses* and *computes* the edits. It never touches the
filesystem or runs commands: callers resolve paths and apply the returned
operations through the normal safety gate and backup flow. That keeps every
write backed up by ``recover`` and every path checked by ``resolve_path``.
"""

from __future__ import annotations

from dataclasses import dataclass

BEGIN = "*** Begin Patch"
END = "*** End Patch"
UPDATE = "*** Update File:"
ADD = "*** Add File:"
DELETE = "*** Delete File:"


@dataclass(slots=True)
class Operation:
    kind: str            # "update" | "add" | "delete"
    path: str
    lines: list[str]     # update: context/old/new; add: "+" lines; delete: empty


def parse_patch(text: str) -> list[Operation]:
    """Parse a patch body into operations; raise ValueError on malformed input."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != BEGIN:
        raise ValueError("patch must start with '*** Begin Patch'")
    if lines[-1].strip() != END:
        raise ValueError("patch must end with '*** End Patch'")

    operations: list[Operation] = []
    current: Operation | None = None
    for raw in lines[1:-1]:
        line = raw.rstrip()
        if line.startswith(UPDATE):
            current = Operation("update", line[len(UPDATE):].strip(), [])
            operations.append(current)
        elif line.startswith(ADD):
            current = Operation("add", line[len(ADD):].strip(), [])
            operations.append(current)
        elif line.startswith(DELETE):
            current = Operation("delete", line[len(DELETE):].strip(), [])
            operations.append(current)
        elif line.startswith("@@") or not line:
            continue  # hunk marker or blank separator
        elif current is not None:
            current.lines.append(raw)
        else:
            raise ValueError("patch content before any file header")
    if not operations:
        raise ValueError("patch contains no file operations")
    for op in operations:
        if not op.path:
            raise ValueError("file header is missing a path")
    return operations


def apply_update(original: str, lines: list[str]) -> str:
    """Apply one hunk's -/+/context lines to the original text.

    Context lines start with a space, removals with '-', additions with '+'.
    The first matching occurrence of the old block is replaced. This is a
    deliberately simple, deterministic patcher — not a fuzzy patch tool.
    """
    old: list[str] = []
    new: list[str] = []
    for raw in lines:
        if raw.startswith("+"):
            new.append(raw[1:])
        elif raw.startswith("-"):
            old.append(raw[1:])
        elif raw.startswith(" "):
            old.append(raw[1:])
            new.append(raw[1:])
        else:
            raise ValueError(f"invalid patch line: {raw[:60]}")
    if not old:
        raise ValueError("update hunk has no old/context lines")

    source = original.splitlines(keepends=True)
    # Compare without trailing newlines so line-ending style does not matter.
    stripped = [s.rstrip("\r\n") for s in source]
    block = [line.rstrip("\r\n") for line in old]
    for i in range(len(stripped) - len(block) + 1):
        if stripped[i:i + len(block)] == block:
            result = source[:i] + [line + "\n" for line in new] + source[i + len(block):]
            return "".join(result)
    raise ValueError("old lines not found in file; read the file again")


def apply_add(lines: list[str]) -> str:
    """Build file content from '+' lines of an Add File operation."""
    if not lines or not all(line.startswith("+") for line in lines):
        raise ValueError("add hunk must contain only '+' lines")
    return "".join(line[1:] + "\n" for line in lines)
