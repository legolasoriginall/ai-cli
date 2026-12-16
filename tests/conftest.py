"""Shared fixtures.

`ai_server` keeps its state in module globals (MODEL, CACHE, SERVER_TOKEN,
rate-limit buckets ...) and several suites mutate them directly. Without a
restore between tests the mutation leaks into every later file: a leaked
`SERVER_TOKEN` turns real-server tests into 401s, a leaked MagicMock `CACHE`
crashes `/cache/stats` with "not JSON serializable", and a shared rate-limit
bucket returns 429 halfway through the suite. Snapshot the module dict
around every test so each file runs in a clean, process-like state instead
of every suite re-implementing teardown.
"""

from collections.abc import Iterator
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _isolate_ai_server_state() -> Iterator[None]:
    import ai_server

    saved: dict[str, Any] = dict(ai_server.__dict__)
    yield
    ai_server.__dict__.clear()
    ai_server.__dict__.update(saved)
