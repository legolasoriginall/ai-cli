"""Verification evidence ledger and repeated-failure guard.

Two small, complementary guards inspired by AlphaCode's goal-evidence docs:

* **Evidence ledger** — every command the agent runs as a *check* (pytest,
  pyflakes, build, lint…) is recorded together with a fingerprint of the
  working tree. Any later file mutation revokes that evidence, so a
  "Verified:" claim can never point at a run that predates the last edit.
* **Failure guard** — identical failing commands are fingerprinted. Repeating
  the same failure more than ``FAILURE_LIMIT`` times in one turn stops the
  loop instead of burning iterations on a command that cannot succeed.

Everything here is pure in-memory bookkeeping: no filesystem writes, no
subprocesses. The agent decides what to do with the answers.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

# Commands whose success counts as evidence that the tree is healthy.
CHECK_PATTERNS = (
    r"\bpytest\b", r"\bpyflakes\b", r"\bflake8\b", r"\bruff\b", r"\bmypy\b",
    r"\bpylint\b", r"\bnpm test\b", r"\bnpm run (?:build|lint|test)\b",
    r"\byarn (?:test|build|lint)\b", r"\bpnpm (?:test|build|lint)\b",
    r"\bgo (?:test|build|vet)\b", r"\bcargo (?:test|build|check)\b",
    r"\btsc\b", r"\bmake (?:test|check|build)\b", r"\bbash -n\b",
    r"\breview_gate\.py\b", r"\bpython3? -m compileall\b",
)
_CHECK_RE = re.compile("|".join(CHECK_PATTERNS))

# How many identical failures are tolerated before the loop is stopped.
FAILURE_LIMIT = 3


@dataclass(slots=True)
class Evidence:
    """One recorded check result."""

    command: str
    ok: bool
    stamp: int          # tree fingerprint at the time of the check
    stale: bool = False


@dataclass(slots=True)
class Ledger:
    """Evidence collected during one agent turn."""

    entries: list[Evidence] = field(default_factory=list)
    stamp: int = 0
    mutations: int = 0

    # -- tree fingerprint ---------------------------------------------------

    def touch(self) -> None:
        """Record that the working tree changed, revoking prior evidence."""
        self.mutations += 1
        self.stamp += 1
        for entry in self.entries:
            entry.stale = True

    # -- recording ----------------------------------------------------------

    def record(self, command: str, ok: bool) -> None:
        """Record a check result against the current tree fingerprint."""
        self.entries.append(Evidence(command=command, ok=ok, stamp=self.stamp))

    def check(self, command: str) -> bool:
        """Record ``command`` if it looks like a check; return whether it was."""
        if not is_check(command):
            return False
        self.record(command, ok=True)
        return True

    # -- reporting ----------------------------------------------------------

    def fresh(self) -> list[Evidence]:
        """Successful checks that still describe the current tree."""
        return [e for e in self.entries if e.ok and not e.stale]

    def stale(self) -> list[Evidence]:
        """Checks invalidated by a later mutation."""
        return [e for e in self.entries if e.ok and e.stale]

    def summary(self) -> str:
        """Human-readable one-liner for the REPL and the model context."""
        if not self.entries:
            return "No verification recorded this turn."
        fresh, stale = self.fresh(), self.stale()
        parts = [f"{len(fresh)} fresh", f"{len(stale)} stale"]
        failed = [e for e in self.entries if not e.ok]
        if failed:
            parts.append(f"{len(failed)} failed")
        if self.mutations:
            parts.append(f"{self.mutations} change(s) since first check")
        return "Evidence: " + ", ".join(parts)

    def context_block(self) -> str:
        """Compact block injected into the model prompt."""
        if not self.entries:
            return ""
        lines = ["Verification evidence for this turn:"]
        for entry in self.entries[-6:]:
            mark = "STALE" if entry.stale else ("ok" if entry.ok else "FAILED")
            lines.append(f"- [{mark}] {entry.command[:120]}")
        if self.stale():
            lines.append("Stale checks predate the latest edit: rerun before "
                         "claiming 'Verified:'.")
        return "\n".join(lines)


def is_check(command: str) -> bool:
    """Return True when a shell command looks like a verification step."""
    return bool(_CHECK_RE.search(command or ""))


def fingerprint(text: str) -> str:
    """Stable short hash for failure de-duplication."""
    digest = hashlib.sha256((text or "").strip().encode("utf-8", "replace"))
    return digest.hexdigest()[:16]


class FailureGuard:
    """Count identical failing tool invocations inside one turn."""

    def __init__(self, limit: int = FAILURE_LIMIT) -> None:
        self.limit = limit
        self.counts: dict[str, int] = {}
        self.tripped: str = ""

    def observe(self, key: str, ok: bool) -> bool:
        """Track a call outcome; return True when the same failure repeats too often."""
        token = fingerprint(key)
        if ok:
            # A success clears the streak for this call: the agent made progress.
            self.counts.pop(token, None)
            return False
        self.counts[token] = self.counts.get(token, 0) + 1
        if self.counts[token] >= self.limit:
            self.tripped = key
            return True
        return False

    def reset(self) -> None:
        self.counts.clear()
        self.tripped = ""
