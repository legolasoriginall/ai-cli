"""Tests for the llmfit Python module (llmfit-python/src/llmfit/)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

import llmfit
from llmfit import find_llmfit_bin


def test_find_llmfit_bin_raises_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests that find_llmfit_bin raises a BinaryNotFoundError when the binary is missing."""
    monkeypatch.setattr(Path, "is_file", lambda _: False)
    with pytest.raises(llmfit.BinaryNotFoundError):
        find_llmfit_bin()


def _binary_or_skip() -> Path:
    """Return the packaged llmfit binary, or skip when it is not installed.

    Running the tests from a source checkout without building the Rust
    binary (or installing the wheel) must not look like a code failure.
    """
    try:
        return find_llmfit_bin()
    except llmfit.BinaryNotFoundError:
        pytest.skip("llmfit Rust binary not installed (cargo build or wheel install required)")


def test_binary_path_is_path() -> None:
    """Tests that find_llmfit_bin returns a Path object."""
    assert isinstance(_binary_or_skip(), Path)


@pytest.mark.rust_integration
def test_binary_runs() -> None:
    """Tests that the llmfit binary runs successfully."""
    result = subprocess.run([_binary_or_skip(), "--help"], capture_output=True, check=False)
    assert result.returncode == 0


def test_version() -> None:
    """Tests that llmfit.__version__ is a valid semantic version."""
    if llmfit.__version__ == "unknown":
        pytest.skip("llmfit package metadata unavailable (package not installed)")
    assert re.match(r"^\d+\.\d+\.\d+$", llmfit.__version__) is not None
