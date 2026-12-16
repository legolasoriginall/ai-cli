"""Regression test for scripts/version_bump.py changelog handling.

The heading insertion used re.sub with a ^ anchor but no re.MULTILINE, so
it only matched at the very start of the file and silently inserted
nothing — a release would ship with no version section in CHANGELOG.md.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "version_bump.py"


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("version_bump", _SCRIPT)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["version_bump"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_update_changelog_inserts_version_heading(tmp_path: Path, monkeypatch: Any) -> None:
    version_bump = _load_module()
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "# Changelog\n\n## [Unreleased]\n\n### Added\n- thing\n\n## [1.2.3] - 2020-01-01\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(version_bump, "CHANGELOG", changelog)

    version_bump.update_changelog("1.3.0")

    text = changelog.read_text(encoding="utf-8")
    assert "## [Unreleased]\n\n## [1.3.0] - " in text
    # The unreleased body now sits under the new version heading.
    assert text.index("## [1.3.0]") < text.index("- thing") < text.index("## [1.2.3]")


def test_write_version_keeps_bash_assignment_unspaced(tmp_path: Path, monkeypatch: Any) -> None:
    """`ai` is bash: VERSION = "x" (spaced) runs VERSION as a command."""
    version_bump = _load_module()
    ai_file = tmp_path / "ai"
    ai_file.write_text('#!/usr/bin/env bash\nVERSION="1.2.3"\n')
    launcher = tmp_path / "ai_launcher.py"
    launcher.write_text('VERSION = "1.2.3"\n')
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('version = "1.2.3"\n')
    monkeypatch.setattr(version_bump, "AI_FILE", ai_file)
    monkeypatch.setattr(version_bump, "AI_LAUNCHER", launcher)
    monkeypatch.setattr(version_bump, "PY_PROJECT", pyproject)

    version_bump.write_version("1.3.0")

    assert ai_file.read_text() == '#!/usr/bin/env bash\nVERSION="1.3.0"\n'
    assert launcher.read_text() == 'VERSION = "1.3.0"\n'
    assert pyproject.read_text() == 'version = "1.3.0"\n'
