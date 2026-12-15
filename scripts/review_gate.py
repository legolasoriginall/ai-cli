#!/usr/bin/env python3
"""Local review gate: runs the same checks as CI.

Usage:
    python3 scripts/review_gate.py
"""
import glob
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _files() -> list[str]:
    return (
        sorted(glob.glob("*.py"))
        + sorted(glob.glob("distributed_ai/*.py"))
        + sorted(glob.glob("tests/*.py"))
    )


def run(cmd: list[str]) -> int:
    print(f"$ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=ROOT)
    return result.returncode


def main() -> int:
    files = _files()
    checks = [
        ["python3", "-m", "pyflakes", *files],
        ["python3", "-m", "flake8", "-j1", *files],
        ["python3", "-m", "mypy", *files],
        # Run unit tests only (marketplace, pwa, webrtc, sdk, observability).
        # Multimodal tests are run in a separate gate with optional deps.
        ["python3", "-m", "pytest", "tests/test_marketplace.py",
         "tests/test_web_ui.py", "tests/test_webrtc.py",
         "tests/test_sdk.py", "tests/test_observability.py", "-q"],
        ["bash", "-n", "ai"],
        ["bash", "-n", "install.sh"],
    ]
    for cmd in checks:
        rc = run(cmd)
        if rc != 0:
            print(f"FAILED: {' '.join(cmd)} (exit {rc})")
            return rc
    print("All review-gate checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
PY