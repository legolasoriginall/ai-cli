"""Console entry point for ``pip install`` users.

Delegates to the bundled bash launcher so behaviour stays identical to
``./ai`` while giving ``pip``/``uv`` a callable to install.
"""
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    here = Path(__file__).resolve().parent
    launcher = here / "ai"
    if not launcher.is_file():
        # Fall back to an installed copy.
        for candidate in ("/usr/local/bin/ai", "/usr/bin/ai"):
            if os.path.isfile(candidate):
                launcher = Path(candidate)
                break
    if not launcher.is_file():
        print("ai launcher not found", file=sys.stderr)
        return 2
    return subprocess.call([str(launcher), *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())
