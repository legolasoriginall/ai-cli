#!/usr/bin/env python3
"""Local review gate: runs the same checks as CI.

Usage:
    python3 scripts/review_gate.py             # every check, in order
    python3 scripts/review_gate.py mypy pytest  # selected checks only

Check names: syntax, pyflakes, flake8, mypy, pytest, bash.
CI runs each check as its own workflow step, so a failure names the
exact check instead of hiding inside one opaque "review gate" step.
"""
import glob
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Unit suites that must pass with no optional extras installed. The
# multimodal/pwa/e2e suites need extras and run in the CI coverage step.
UNIT_TESTS = [
    "tests/test_marketplace.py",
    "tests/test_web_ui.py",
    "tests/test_webrtc.py",
    "tests/test_sdk.py",
    "tests/test_observability.py",
]


def _files() -> list[str]:
    return (
        sorted(glob.glob("*.py"))
        + sorted(glob.glob("distributed_ai/*.py"))
        + sorted(glob.glob("tests/*.py"))
    )


def _checks() -> dict[str, list[str]]:
    files = _files()
    py = sys.executable  # the interpreter that has the tools installed
    return {
        # Guards the Python 3.11 matrix job against 3.12-only syntax.
        "syntax": [py, "scripts/check_py311_syntax.py"],
        "pyflakes": [py, "-m", "pyflakes", *files],
        # Style limits are passed explicitly (mirrors .flake8) so the
        # result never depends on config discovery in the cwd — in CI
        # the default 79-char limit turned every long line into E501.
        "flake8": [
            py, "-m", "flake8", "-j1",
            "--max-line-length=120",
            "--extend-ignore=W291,W293",
            *files,
        ],
        "mypy": [py, "-m", "mypy", *files],
        "pytest": [py, "-m", "pytest", *UNIT_TESTS, "-q"],
        "bash": ["bash", "-c", "bash -n ai && bash -n install.sh"],
    }


def main(argv: list[str]) -> int:
    checks = _checks()
    unknown = [name for name in argv if name not in checks]
    if unknown:
        print(f"Unknown check(s): {', '.join(unknown)}")
        print(f"Available: {', '.join(checks)}")
        return 2
    for name in argv or list(checks):
        cmd = checks[name]
        print(f"$ {' '.join(cmd)}")
        code = subprocess.run(cmd, cwd=ROOT).returncode
        if code != 0:
            print(f"FAILED: {name} (exit {code})")
            return code
    print("Selected checks passed." if argv else "All review-gate checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
