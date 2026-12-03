"""The piped installer must not hold a slow link hostage.

Two independent fixes are covered here: the source archive is small enough to
finish, and a lite install works without downloading torch at all.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_installer_shell_syntax():
    assert subprocess.run(["bash", "-n", str(ROOT / "install.sh")],
                          capture_output=True).returncode == 0


def test_lite_install_is_usable_and_offline(tmp_path):
    """A local, lite install needs no index at all and still runs the CLI."""
    prefix = tmp_path / "prefix"
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "PREFIX": str(prefix),
        "AI_CLI_LITE": "1",
        "AI_CLI_PYTHON": "/usr/bin/python3",
    }
    result = subprocess.run(
        ["bash", str(ROOT / "install.sh")], cwd=ROOT, env=env,
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "Lite install" in result.stdout
    assert "Installing dependencies" not in result.stdout

    launcher = prefix / "bin" / "ai"
    assert launcher.is_file()
    version = subprocess.run([str(launcher), "--version"], env=env,
                             capture_output=True, text=True, timeout=60)
    assert version.returncode == 0, version.stderr
    assert "ai " in version.stdout

    # The heavy stack really was skipped, not just hidden from the output.
    venv_python = prefix / "lib" / "ai-cli" / "venv" / "bin" / "python"
    probe = subprocess.run([str(venv_python), "-c", "import torch"],
                           capture_output=True, timeout=60)
    assert probe.returncode != 0


def test_release_archive_excludes_the_rust_subproject():
    """35 MB of llmfit used to travel with a CLI that never installs it."""
    if not (ROOT / ".git").exists():
        pytest.skip("no git checkout")
    archive = subprocess.run(["git", "archive", "HEAD"], cwd=ROOT,
                             capture_output=True, check=True).stdout
    listing = subprocess.run(["tar", "-tf", "-"], input=archive,
                             capture_output=True, check=True).stdout.decode()
    names = [name for name in listing.splitlines() if name.strip()]
    assert names, "archive is empty"
    assert not any(name.startswith("llmfit/") for name in names)
    assert not any(name.startswith("tests/") for name in names)
    # What the installer actually copies must still be there.
    for needed in ("ai", "install.sh", "requirements.txt"):
        assert any(name.endswith("/" + needed) for name in names), needed
    assert any("/skills/pentest/SKILL.md" in name for name in names)
