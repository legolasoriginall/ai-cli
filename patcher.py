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

A single ``Update File`` may contain several ``@@`` hunks; each hunk is matched
and applied independently, exactly like a unified diff.

This module only *parses* and *computes* the edits. It never touches the
filesystem or runs commands: callers resolve paths and apply the returned
operations through the normal safety gate and backup flow. That keeps every
write backed up by ``recover`` and every path checked by ``resolve_path``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

BEGIN = "*** Begin Patch"
END = "*** End Patch"
UPDATE = "*** Update File:"
ADD = "*** Add File:"
DELETE = "*** Delete File:"

HUNK = "@@"


@dataclass(slots=True)
class Operation:
    kind: str                              # "update" | "add" | "delete"
    path: str
    hunks: list[list[str]] = field(default_factory=list)

    @property
    def lines(self) -> list[str]:
        """All hunk lines flattened (convenience for reporting and tests)."""
        return [line for hunk in self.hunks for line in hunk]


HEADERS = ((UPDATE, "update"), (ADD, "add"), (DELETE, "delete"))


def _header_operation(raw: str) -> Operation | None:
    """Return the operation a ``*** X File:`` header starts, else None."""
    for prefix, kind in HEADERS:
        if raw.startswith(prefix):
            return Operation(kind, raw[len(prefix):].strip())
    return None


def parse_patch(text: str) -> list[Operation]:
    """Parse a patch body into operations; raise ValueError on malformed input."""
    lines = text.splitlines()
    # Models often pad the fenced block with blank lines; ignore them.
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines or lines[0].strip() != BEGIN:
        raise ValueError("patch must start with '*** Begin Patch'")
    if lines[-1].strip() != END:
        raise ValueError("patch must end with '*** End Patch'")

    operations: list[Operation] = []
    current: Operation | None = None
    hunk: list[str] | None = None

    for raw in lines[1:-1]:
        header = raw.rstrip()
        operation = _header_operation(header)
        if operation is not None:
            current, hunk = operation, None
            operations.append(operation)
            continue
        if current is None:
            raise ValueError("patch content before any file header")
        if header.startswith(HUNK):
            # A new hunk starts; any trailing hint after @@ is ignored.
            hunk = []
            current.hunks.append(hunk)
            continue
        if not header:
            continue  # blank separator between hunks
        if hunk is None:
            hunk = []
            current.hunks.append(hunk)
        hunk.append(raw)

    if not operations:
        raise ValueError("patch contains no file operations")
    for op in operations:
        if not op.path:
            raise ValueError("file header is missing a path")
        if op.kind == "update" and not any(op.hunks):
            raise ValueError(f"update for {op.path} has no hunk lines")
    return operations


def apply_update(original: str, hunks: list[list[str]]) -> str:
    """Apply every hunk of one Update File operation, in order.

    Context lines start with a space, removals with '-', additions with '+'.
    Each hunk replaces the first matching occurrence of its old block. Later
    hunks are matched against the text produced by earlier ones, so line
    numbers stay consistent without any explicit offset arithmetic.
    """
    text = original
    for index, hunk in enumerate(hunks, start=1):
        if not hunk:
            continue
        try:
            text = _apply_hunk(text, hunk)
        except ValueError as exc:
            raise ValueError(f"hunk {index}: {exc}") from exc
    return text


def _apply_hunk(original: str, lines: list[str]) -> str:
    """Apply a single hunk's -/+/context lines to the original text."""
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
    newline = "\r\n" if "\r\n" in original else "\n"
    # Compare without trailing newlines so line-ending style does not matter.
    stripped = [s.rstrip("\r\n") for s in source]
    block = [line.rstrip("\r\n") for line in old]
    for i in range(len(stripped) - len(block) + 1):
        if stripped[i:i + len(block)] == block:
            replacement = [line + newline for line in new]
            result = source[:i] + replacement + source[i + len(block):]
            return "".join(result)
    raise ValueError("old lines not found in file; read the file again")


def apply_add(lines: list[str]) -> str:
    """Build file content from '+' lines of an Add File operation."""
    if not lines or not all(line.startswith("+") for line in lines):
        raise ValueError("add hunk must contain only '+' lines")
    return "".join(line[1:] + "\n" for line in lines)
