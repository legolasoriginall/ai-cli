"""distributed_ai/multimodal.py once had a SyntaxError (invalid nesting in
load_image) so the review gate could not even parse it. Guard the parse —
and, when deps are present, that __all__ only names real symbols."""

import ast
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parent.parent / "distributed_ai" / "multimodal.py"


def test_multimodal_source_parses() -> None:
    ast.parse(SOURCE.read_text(encoding="utf-8"))


def test_multimodal_all_exports_exist() -> None:
    pytest.importorskip("aiohttp")
    pytest.importorskip("aiofiles")
    import sys

    sys.path.insert(0, str(SOURCE.parent.parent))
    import distributed_ai.multimodal as mm

    for name in mm.__all__:
        assert hasattr(mm, name), name
