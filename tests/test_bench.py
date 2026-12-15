"""Tests for bench.py: result storage, formatting, and mocked generation paths."""

import json
from pathlib import Path
from typing import Any

import bench


class _FakeTokenizer:
    def encode(self, text: str, add_special_tokens: bool = True) -> list[int]:
        return [0] * len(text.split())


class _FakeModel:
    tokenizer = _FakeTokenizer()


def test_load_results_missing_file(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(bench, "BENCH_FILE", tmp_path / "bench.json")
    assert bench.load_results() == {"results": []}
    assert bench.recent() == []


def test_load_results_corrupt_file(tmp_path: Path, monkeypatch: Any) -> None:
    bench_file = tmp_path / "bench.json"
    bench_file.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(bench, "BENCH_FILE", bench_file)
    assert bench.load_results() == {"results": []}


def test_save_and_recent(tmp_path: Path, monkeypatch: Any) -> None:
    bench_file = tmp_path / "nested" / "bench.json"
    monkeypatch.setattr(bench, "BENCH_FILE", bench_file)
    for i in range(3):
        bench.save_result({"model": "m", "tokens_per_second": float(i)})
    data = json.loads(bench_file.read_text(encoding="utf-8"))
    assert len(data["results"]) == 3
    assert [r["tokens_per_second"] for r in bench.recent(2)] == [1.0, 2.0]


def test_format_result() -> None:
    entry = {
        "model": "gpt2",
        "tokens_per_second": 12.5,
        "tokens": 50,
        "seconds": 4.0,
    }
    assert bench.format_result(entry) == "gpt2: 12.5 tok/s (50 tokens in 4.0s)"


def test_run_benchmark_via_server(tmp_path: Path, monkeypatch: Any) -> None:
    import ai_client

    monkeypatch.setattr(bench, "BENCH_FILE", tmp_path / "bench.json")
    monkeypatch.setattr(ai_client, "is_running", lambda timeout=2.0: True)
    monkeypatch.setattr(ai_client, "generate", lambda payload: "one two three four")

    entry = bench.run_benchmark(model_id="fake-model", max_new_tokens=4)
    assert entry["model"] == "fake-model"
    assert entry["tokens"] == 4
    assert entry["tokens_per_second"] > 0
    assert bench.load_results()["results"]  # persisted


def test_run_benchmark_local_fallback(tmp_path: Path, monkeypatch: Any) -> None:
    import ai_client

    monkeypatch.setattr(bench, "BENCH_FILE", tmp_path / "bench.json")
    monkeypatch.setattr(ai_client, "is_running", lambda timeout=2.0: False)
    monkeypatch.setattr(bench, "load_model", lambda model_id: _FakeModel())

    def fake_generate(model: Any, prompt: str, **kwargs: Any) -> str:
        return "alpha beta gamma"

    monkeypatch.setattr(bench, "generate_reply", fake_generate)
    entry = bench.run_benchmark(model_id="fake-local", max_new_tokens=3)
    assert entry["model"] == "fake-local"
    assert entry["tokens"] == 3
    assert entry["tokens_per_second"] > 0
