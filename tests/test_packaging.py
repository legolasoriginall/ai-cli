"""Packaging regression tests.

A module that is imported by shipped code but missing from `py-modules` only
fails once a user installs the wheel: the source tree still works because the
file is right there on disk. `autopilot` importing `audit` broke `ai auto`
that way, so the declared module list is checked against the real import graph.
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _declared_modules() -> set[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return set(data["tool"]["setuptools"]["py-modules"])


def _local_module_names() -> set[str]:
    return {path.stem for path in ROOT.glob("*.py")}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_every_module_imported_by_shipped_code_is_declared() -> None:
    declared = _declared_modules()
    local = _local_module_names()
    missing: set[tuple[str, str]] = set()
    for name in declared:
        for imported in _imports(ROOT / f"{name}.py"):
            if imported in local and imported not in declared:
                missing.add((name, imported))
    assert not missing, f"imported but not in py-modules: {sorted(missing)}"


def test_declared_modules_all_exist() -> None:
    for name in _declared_modules():
        assert (ROOT / f"{name}.py").is_file(), f"{name}.py is declared but missing"


def test_autopilot_accepts_the_flags_the_cli_passes() -> None:
    # `ai auto` forwards dry_run/assume_yes; a mismatch is an immediate
    # TypeError at runtime, not at import time.
    import inspect

    import autopilot

    params = inspect.signature(autopilot.run_autopilot).parameters
    assert "dry_run" in params
    assert "assume_yes" in params


def test_ci_matrix_matches_requires_python() -> None:
    """CI must not test a version the package refuses to install on.

    tomllib (stdlib on 3.11+) is imported by this very test module, so a 3.10
    job fails collection before pytest starts. requires-python is >=3.11; the
    matrices were lowered to match instead of pretending 3.10 works.
    """
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requires = data["project"]["requires-python"]
    assert requires == ">=3.11", requires

    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert '"3.10"' not in ci and "'3.10'" not in ci
    for version in ("3.11", "3.12"):
        assert f'"{version}"' in ci or f"'{version}'" in ci
