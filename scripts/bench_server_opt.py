#!/usr/bin/env python3
"""Benchmark ai_server optimizations against a fake model (no torch).

Starts ai_server.Handler on an ephemeral localhost port with a FakeModel
whose complete() sleeps 0.15 s per call, then measures:

  a. sequential baseline   8 distinct POST /generate, one by one
  b. coalescing            8 concurrent identical POST /generate
  c. semantic cache        "hello world" then "hello there"
                           (fake embeddings give them cosine 1.0)
  d. embeddings cache      ["alpha", "beta"] then ["beta", "gamma"]

Prints a table (name, requests, model_calls, elapsed_s) plus per-section
notes describing what was actually observed. Sections whose server-side
symbols have not landed yet are reported as SKIP / unoptimized rather
than failing: this script is evidence, not a gate. Exits 0 when it runs
to completion. Total runtime is a few seconds.

Usage: python3 scripts/bench_server_opt.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import aiohttp

import ai_server

COMPLETE_DELAY_S = 0.15
REQUESTS_PER_SECTION = 8

# Attribute names the (concurrently developed) optimizations may use.
# Everything is touched only when present, so this script also runs
# against a server that predates all of them.
SEMANTIC_ENABLED_ATTRS = (
    "SEMANTIC_CACHE_ENABLED",
    "AI_SEMANTIC_CACHE_ENABLED",
    "ENABLE_SEMANTIC_CACHE",
    "SEMANTIC_ENABLED",
    "SEMANTIC_CACHE_ON",
    "AI_SEMANTIC_CACHE_ON",
)
SEMANTIC_STORE_ATTRS = (
    "SEMANTIC_CACHE",
    "_SEMANTIC_CACHE",
    "AI_SEMANTIC_CACHE",
    "_SEMANTIC_ENTRIES",
    "SEMANTIC_ENTRIES",
    "_SEMANTIC_STORE",
    "SEMANTIC_STORE",
)
CACHE_ATTRS = (
    "CACHE",
    "_CACHE",
    "EMBED_CACHE",
    "_EMBED_CACHE",
    "EMBEDDING_CACHE",
    "_EMBEDDING_CACHE",
    "EMBEDDINGS_CACHE",
    "_EMBEDDINGS_CACHE",
)
INFLIGHT_ATTRS = (
    "_INFLIGHT",
    "INFLIGHT",
    "_INFLIGHT_REQUESTS",
    "INFLIGHT_REQUESTS",
    "_PENDING_REQUESTS",
)


@dataclass
class BenchRow:
    """One row of the results table."""

    name: str
    requests: int
    model_calls: int | str
    elapsed_s: float
    detail: str = ""


class FakeModel:
    """Thread-safe fake: complete() sleeps; embeddings by "hello" prefix."""

    tokenizer: Any = None

    def __init__(self, delay_s: float = COMPLETE_DELAY_S) -> None:
        self._delay_s = delay_s
        self._lock = threading.Lock()
        self._complete_calls = 0
        self._embed_batches: list[list[str]] = []

    @property
    def complete_calls(self) -> int:
        with self._lock:
            return self._complete_calls

    @property
    def embed_batch_count(self) -> int:
        with self._lock:
            return len(self._embed_batches)

    def embed_batches_since(self, index: int) -> list[list[str]]:
        with self._lock:
            return [list(batch) for batch in self._embed_batches[index:]]

    def complete(
        self,
        messages: list[dict[str, str]],
        max_new_tokens: int = 150,
        temperature: float = 0.7,
        top_p: float = 0.95,
    ) -> str:
        with self._lock:
            self._complete_calls += 1
        time.sleep(self._delay_s)
        prompt = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                prompt = str(message.get("content", ""))
                break
        return f"fake:{prompt}"

    def embeddings(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            self._embed_batches.append(list(texts))
        return [[1.0, 0.0] if t.startswith("hello") else [0.0, 1.0] for t in texts]

    def encode(self, texts: list[str]) -> list[list[float]]:
        return self.embeddings(texts)


def _clear_attr(name: str) -> None:
    obj = getattr(ai_server, name, None)
    clear = getattr(obj, "clear", None)
    if callable(clear):
        try:
            clear()
        except Exception:  # noqa: BLE001 - best-effort cache reset
            pass


def clear_server_caches() -> None:
    """Clear exact/embed/semantic caches and any idle in-flight registry."""
    for name in CACHE_ATTRS + SEMANTIC_STORE_ATTRS + INFLIGHT_ATTRS:
        if hasattr(ai_server, name):
            _clear_attr(name)


def semantic_supported() -> bool:
    """True when ai_server exposes any semantic-cache symbol."""
    names = SEMANTIC_ENABLED_ATTRS + SEMANTIC_STORE_ATTRS
    return any(hasattr(ai_server, name) for name in names)


def set_semantic(enabled: bool) -> dict[str, Any]:
    """Set semantic-cache switches that exist; returns saved state."""
    saved: dict[str, Any] = {"__env__": os.environ.get("AI_SEMANTIC_CACHE")}
    for name in SEMANTIC_ENABLED_ATTRS:
        if hasattr(ai_server, name):
            saved[name] = getattr(ai_server, name)
            setattr(ai_server, name, enabled)
    if enabled:
        os.environ["AI_SEMANTIC_CACHE"] = "1"
    else:
        os.environ.pop("AI_SEMANTIC_CACHE", None)
    return saved


def restore_semantic(saved: dict[str, Any]) -> None:
    for name, value in saved.items():
        if name == "__env__":
            if value is None:
                os.environ.pop("AI_SEMANTIC_CACHE", None)
            else:
                os.environ["AI_SEMANTIC_CACHE"] = str(value)
        elif hasattr(ai_server, name):
            setattr(ai_server, name, value)


async def post_json(
    session: aiohttp.ClientSession, url: str, payload: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    async with session.post(url, json=payload) as resp:
        text = await resp.text()
    try:
        body = json.loads(text)
    except ValueError:
        return resp.status, {"_raw": text[:200]}
    if not isinstance(body, dict):
        return resp.status, {"_value": body}
    return resp.status, body


def _warn(name: str, status: int, body: dict[str, Any]) -> None:
    if status != 200:
        print(f"  WARN {name}: HTTP {status} {body.get('error', body)}")


async def bench_sequential(
    session: aiohttp.ClientSession, base_url: str, fake: FakeModel
) -> BenchRow:
    print("\n== a. sequential baseline (8 distinct prompts) ==")
    clear_server_caches()
    start_calls = fake.complete_calls
    start = time.perf_counter()
    statuses: list[int] = []
    for i in range(REQUESTS_PER_SECTION):
        status, body = await post_json(
            session, base_url + "/generate",
            {"prompt": f"sequential prompt {i}", "max_new_tokens": 16},
        )
        statuses.append(status)
        _warn("sequential", status, body)
    elapsed = time.perf_counter() - start
    calls = fake.complete_calls - start_calls
    detail = f"statuses={statuses}; expect model_calls=8 (distinct prompts)"
    return BenchRow("sequential-baseline", REQUESTS_PER_SECTION, calls, elapsed, detail)


async def bench_coalescing(
    session: aiohttp.ClientSession, base_url: str, fake: FakeModel
) -> BenchRow:
    print("\n== b. coalescing (8 concurrent identical) ==")
    clear_server_caches()
    payload = {"prompt": "coalesce identical prompt", "max_new_tokens": 16}
    start_calls = fake.complete_calls
    start = time.perf_counter()
    results = await asyncio.gather(
        *(post_json(session, base_url + "/generate", payload)
          for _ in range(REQUESTS_PER_SECTION))
    )
    elapsed = time.perf_counter() - start
    statuses = [status for status, _ in results]
    texts = {str(body.get("generated_text", "")) for _, body in results}
    for status, body in results:
        _warn("coalescing", status, body)
    calls = fake.complete_calls - start_calls
    detail = (
        f"statuses={statuses} distinct_texts={len(texts)}; "
        "expect model_calls=1 if request coalescing landed, else 8"
    )
    return BenchRow("concurrent-identical", REQUESTS_PER_SECTION, calls, elapsed, detail)


def _is_semantic_hit(body: dict[str, Any]) -> bool:
    if body.get("semantic") is True or body.get("semantic_cache") is True:
        return True
    return body.get("cache") == "semantic" or body.get("cached") == "semantic"


async def bench_semantic(
    session: aiohttp.ClientSession, base_url: str, fake: FakeModel
) -> BenchRow:
    print("\n== c. semantic cache (hello world -> hello there) ==")
    if not semantic_supported():
        detail = "SKIP: no semantic-cache symbols in ai_server yet"
        print(f"  {detail}")
        return BenchRow("semantic-cache", 2, "-", 0.0, detail)
    saved = set_semantic(True)
    try:
        clear_server_caches()
        start_calls = fake.complete_calls
        start = time.perf_counter()
        s1, b1 = await post_json(
            session, base_url + "/generate",
            {"prompt": "hello world", "max_new_tokens": 16},
        )
        after_first = fake.complete_calls
        s2, b2 = await post_json(
            session, base_url + "/generate",
            {"prompt": "hello there", "max_new_tokens": 16},
        )
        elapsed = time.perf_counter() - start
        _warn("semantic#1", s1, b1)
        _warn("semantic#2", s2, b2)
        flags = {k: b2.get(k) for k in ("cached", "semantic", "semantic_cache", "cache")
                 if k in b2}
        hit = _is_semantic_hit(b2)
        total = fake.complete_calls - start_calls
        on_second = fake.complete_calls - after_first
        detail = (
            f"statuses=[{s1}, {s2}] 2nd_semantic={hit} "
            f"model_calls_on_2nd=+{on_second} 2nd_flags={flags}; "
            "expect total=1, 2nd=+0, semantic=True if landed"
        )
        return BenchRow("semantic-cache", 2, total, elapsed, detail)
    finally:
        restore_semantic(saved)


async def bench_embeddings(
    session: aiohttp.ClientSession, base_url: str, fake: FakeModel
) -> BenchRow:
    print("\n== d. embeddings cache ([alpha,beta] -> [beta,gamma]) ==")
    clear_server_caches()
    batch_index = fake.embed_batch_count
    start_calls = fake.complete_calls
    start = time.perf_counter()
    s1, b1 = await post_json(
        session, base_url + "/embeddings", {"texts": ["alpha", "beta"]})
    s2, b2 = await post_json(
        session, base_url + "/embeddings", {"texts": ["beta", "gamma"]})
    elapsed = time.perf_counter() - start
    _warn("embeddings#1", s1, b1)
    _warn("embeddings#2", s2, b2)
    batches = fake.embed_batches_since(batch_index)
    counts = [b1.get("count"), b2.get("count")]
    detail = (
        f"statuses=[{s1}, {s2}] counts={counts} encode_batches={batches}; "
        "expect [['alpha', 'beta'], ['gamma']] if per-text cache landed, "
        "else [['alpha', 'beta'], ['beta', 'gamma']]"
    )
    calls = fake.complete_calls - start_calls
    return BenchRow("embeddings-cache", 2, calls, elapsed, detail)


async def run_benchmarks(base_url: str, fake: FakeModel) -> list[BenchRow]:
    saved = set_semantic(False)  # keep a/b/d free of semantic hits
    try:
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            rows = [
                await bench_sequential(session, base_url, fake),
                await bench_coalescing(session, base_url, fake),
                await bench_semantic(session, base_url, fake),
                await bench_embeddings(session, base_url, fake),
            ]
            return rows
    finally:
        restore_semantic(saved)


def print_table(rows: list[BenchRow]) -> None:
    print("\n== results ==")
    print(f"{'name':<24} {'requests':>8} {'model_calls':>12} {'elapsed_s':>10}")
    print("-" * 56)
    for row in rows:
        print(f"{row.name:<24} {row.requests:>8} {str(row.model_calls):>12} "
              f"{row.elapsed_s:>10.3f}")
    print("\nnotes:")
    for row in rows:
        print(f"  {row.name}: {row.detail}")


def main() -> int:
    fake = FakeModel()
    saved: dict[str, Any] = {}
    for name in ("MODEL", "MODEL_ID", "SERVER_TOKEN", "RATE_LIMIT_ENABLED"):
        if hasattr(ai_server, name):
            saved[name] = getattr(ai_server, name)
    ai_server.MODEL = fake
    ai_server.MODEL_ID = "fake-bench-model"
    ai_server.SERVER_TOKEN = ""
    if hasattr(ai_server, "RATE_LIMIT_ENABLED"):
        ai_server.RATE_LIMIT_ENABLED = False
    # Deepen the listen backlog (default 5): with 8 simultaneous connects
    # the accept queue overflowed and added ~1s of SYN-retry delay that
    # would otherwise be misread as coalescing overhead.
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), ai_server.Handler, bind_and_activate=False)
    server.request_queue_size = 64
    server.server_bind()
    server.server_activate()
    base_url = f"http://127.0.0.1:{int(server.server_address[1])}"
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    print(f"bench_server_opt: fake model on {base_url} "
          f"(complete sleep {COMPLETE_DELAY_S}s, no torch)")
    thread.start()
    try:
        rows = asyncio.run(run_benchmarks(base_url, fake))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        for name, value in saved.items():
            setattr(ai_server, name, value)
    print_table(rows)
    print("\nExpectations: sequential=8 calls; coalescing=1 if landed else 8; "
          "semantic total=1 with 2nd semantic=true if landed else SKIP/2; "
          "embeddings 2nd batch ['gamma'] if landed else ['beta', 'gamma'].")
    return 0


if __name__ == "__main__":
    sys.exit(main())
