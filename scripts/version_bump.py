#!/usr/bin/env python3
"""Bump version and update CHANGELOG.md.

Usage:
    python3 scripts/version_bump.py patch    # 6.0.0 -> 6.0.1
    python3 scripts/version_bump.py minor    # 6.0.0 -> 6.1.0
    python3 scripts/version_bump.py major    # 6.0.0 -> 7.0.0
    python3 scripts/version_bump.py --set 6.1.0
"""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
AI_FILE = ROOT / "ai"
AI_LAUNCHER = ROOT / "ai_launcher.py"
PY_PROJECT = ROOT / "pyproject.toml"


def read_version() -> str:
    for path in [AI_FILE, AI_LAUNCHER]:
        if path.exists():
            text = path.read_text()
            match = re.search(r'VERSION\s*=\s*["\'](\d+\.\d+\.\d+)["\']', text)
            if match:
                return match.group(1)
    # fallback to pyproject.toml
    text = PY_PROJECT.read_text()
    match = re.search(r'version\s*=\s*["\'](\d+\.\d+\.\d+)["\']', text)
    if match:
        return match.group(1)
    raise RuntimeError("Could not find version")


def write_version(new_version: str):
    """Update VERSION in ai, ai_launcher.py, and pyproject.toml."""
    # `ai` is a bash script: VERSION=x without spaces (spaced, bash tries to
    # run `VERSION` as a command and the launcher dies at startup).
    if AI_FILE.exists():
        text = AI_FILE.read_text()
        text = re.sub(r'VERSION\s*=\s*["\']\d+\.\d+\.\d+["\']', f'VERSION="{new_version}"', text)
        AI_FILE.write_text(text)
    if AI_LAUNCHER.exists():
        text = AI_LAUNCHER.read_text()
        text = re.sub(r'VERSION\s*=\s*["\']\d+\.\d+\.\d+["\']', f'VERSION = "{new_version}"', text)
        AI_LAUNCHER.write_text(text)
    text = PY_PROJECT.read_text()
    text = re.sub(r'version\s*=\s*["\']\d+\.\d+\.\d+["\']', f'version = "{new_version}"', text)
    PY_PROJECT.write_text(text)


def bump_version(current: str, level: str) -> str:
    major, minor, patch = map(int, current.split("."))
    if level == "major":
        return f"{major + 1}.0.0"
    elif level == "minor":
        return f"{major}.{minor + 1}.0"
    elif level == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError(f"Unknown level: {level}")


def update_changelog(new_version: str):
    """Move Unreleased to new version section."""
    today = date.today().isoformat()
    text = CHANGELOG.read_text(encoding="utf-8")
    # Replace [Unreleased] with [vX.Y.Z] - YYYY-MM-DD
    text = re.sub(
        r"^## \[Unreleased\]",
        f"## [Unreleased]\n\n## [{new_version}] - {today}",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    CHANGELOG.write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Bump version and update CHANGELOG")
    parser.add_argument("level", nargs="?", choices=["patch", "minor", "major"], help="Bump level")
    parser.add_argument("--set", dest="set_version", help="Set explicit version")
    args = parser.parse_args()

    current = read_version()
    print(f"Current version: {current}")

    if args.set_version:
        new_version = args.set_version
        if not re.match(r"^\d+\.\d+\.\d+$", new_version):
            print("Version must be X.Y.Z", file=sys.stderr)
            sys.exit(1)
    elif args.level:
        new_version = bump_version(current, args.level)
    else:
        parser.print_help()
        sys.exit(1)

    print(f"New version: {new_version}")

    write_version(new_version)
    update_changelog(new_version)
    print("Done. Remember to git commit and tag.")


if __name__ == "__main__":
    main()