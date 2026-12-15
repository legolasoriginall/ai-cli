#!/usr/bin/env python3
"""Check that every .py file parses under Python 3.11 grammar.

Catches 3.12-only syntax (PEP 695 generics, PEP 701 f-strings) that would
break the CI matrix job running Python 3.11.
"""
import ast
import glob
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    bad: list[str] = []
    patterns = ("*.py", "distributed_ai/*.py", "tests/*.py", "scripts/*.py")
    for pattern in patterns:
        for path in sorted(glob.glob(str(ROOT / pattern))):
            src = Path(path).read_text(encoding="utf-8")
            try:
                ast.parse(src, filename=path, feature_version=(3, 11))
            except SyntaxError as exc:
                bad.append(f"{Path(path).relative_to(ROOT)}:{exc.lineno}: {exc.msg}")
    if bad:
        print("\n".join(bad))
        return 1
    print("OK: all files parse as Python 3.11")
    return 0


if __name__ == "__main__":
    sys.exit(main())
