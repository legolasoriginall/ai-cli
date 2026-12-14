"""Shared CLI argument parsing utilities for ai-cli.

Consolidates common flag parsing patterns used across modules.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def flag_value(args: Sequence[str], flag: str, default: str = "") -> str:
    """Return the value after ``flag`` in ``args``, or ``default``.

    First occurrence wins. Returns empty string if flag not found or has no value.
    """
    if flag in args:
        index = args.index(flag)
        if index + 1 < len(args):
            return args[index + 1]
    return default


def flag_values(args: Sequence[str], flag: str) -> list[str]:
    """Return all values after each occurrence of ``flag`` in ``args``."""
    return [args[i + 1] for i, token in enumerate(args) if token == flag and i + 1 < len(args)]


def parse_ports(raw: str) -> list[int]:
    """Parse a comma-separated port string into a list of ints.

    Only ASCII digits count: ``'²'.isdigit()`` is True but ``int('²')``
    raises, so a bare isdigit() check crashes on Unicode input.
    """
    if not raw:
        return []
    ports: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if token.isascii() and token.isdigit():
            ports.append(int(token))
    return ports


def flag_bool(args: Sequence[str], flag: str) -> bool:
    """Return True if flag is present in args."""
    return flag in args


class FlagParser:
    """Stateful parser for command-line flags.

    Usage:
        fp = FlagParser(args)
        model = fp.value("--model", "default")
        hosts = fp.values("--host")
        verbose = fp.bool("--verbose")
    """

    def __init__(self, args: Sequence[str]) -> None:
        self.args = list(args)
        self._consumed: set[Any] = set()

    def value(self, flag: str, default: str = "") -> str:
        """Get single flag value, mark as consumed."""
        if flag in self.args and flag not in self._consumed:
            index = self.args.index(flag)
            if index + 1 < len(self.args):
                self._consumed.add(flag)
                return self.args[index + 1]
        return default

    def values(self, flag: str) -> list[str]:
        """Get all values for a flag, mark all as consumed."""
        result = []
        for i, token in enumerate(self.args):
            if token == flag and i + 1 < len(self.args):
                result.append(self.args[i + 1])
                self._consumed.add((flag, i))
        return result

    def bool(self, flag: str) -> bool:
        """Check if flag is present."""
        return flag in self.args

    def positional(self) -> list[str]:
        """Get remaining positional arguments (non-flags, non-consumed)."""
        consumed_indices = {idx for item, idx in self._consumed if isinstance(item, tuple)}
        consumed_flags = {flag for flag in self._consumed if isinstance(flag, str)}
        result = []
        i = 0
        while i < len(self.args):
            if self.args[i] in consumed_flags:
                i += 2 if i + 1 < len(self.args) else 1
            elif i in consumed_indices:
                i += 1
            elif not self.args[i].startswith("-"):
                result.append(self.args[i])
                i += 1
            else:
                # Skip unconsumed flags and their values
                i += 2 if i + 1 < len(self.args) and not self.args[i + 1].startswith("-") else 1
        return result
