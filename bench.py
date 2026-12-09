"""Local benchmarking helpers for ai-cli.

Measures real tokens-per-second on the current machine and stores results
locally (no network, no uploads). Inspired by llmfit's benchmark workflow.
"""

import json
import os
import time
from pathlib import Path
from typing import Any, cast

from ai_engine import DEFAULT_MODEL, DEFAULT_TEMPERATURE, generate_reply, load_model

BENCH_FILE = Path(
    os.environ.get(
        "AI_BENCH_FILE",
        os.path.expanduser("~/.local/share/ai-cli/benchmarks.json"),
    )
)

PROMPT = "Write a short note about Linux system administration: "


def _now() -> str:
    import datetime
    return datetime.datetime.now().isoformat(timespec="seconds")


def load_results() -> dict[str, Any]:
    if not BENCH_FILE.exists():
        return {"results": []}
    try:
        return cast(dict[str, Any], json.loads(BENCH_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {"results": []}


def save_result(entry: dict[str, Any]) -> None:
    data = load_results()
    data.setdefault("results", []).append(entry)
    BENCH_FILE.parent.mkdir(parents=True, exist_ok=True)
    BENCH_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def run_benchmark(model_id: str = DEFAULT_MODEL, max_new_tokens: int = 64) -> dict[str, Any]:
    """Run one generation and return measured tokens/second.

    Uses the persistent server when available so model load time is excluded
    from the measurement (that would give a meaningless tok/s on CPU).
    """
    try:
        import ai_client
        if ai_client.is_running():
            # Clear cache so the measurement reflects real generation, not a hit.
            try:
                import urllib.request
                urllib.request.urlopen(
                    ai_client.server_url() + "/cache/clear", data=b"{}", timeout=5
                )
            except Exception:  # noqa: BLE001
                pass
            payload = {"prompt": PROMPT, "max_new_tokens": max_new_tokens}
            start = time.perf_counter()
            generated = ai_client.generate(payload)
            elapsed = time.perf_counter() - start
            tokens = max(1, len(generated.split()))
        else:
            raise RuntimeError("server not running")
    except Exception:  # noqa: BLE001
        model = load_model(model_id)
        tokenizer = getattr(model, "tokenizer", None)
        start = time.perf_counter()
        generated = generate_reply(
            model, PROMPT, max_new_tokens=max_new_tokens,
            temperature=DEFAULT_TEMPERATURE, top_p=0.95,
        )
        elapsed = time.perf_counter() - start
        if tokenizer is not None:
            tokens = len(tokenizer.encode(generated, add_special_tokens=False))
        else:
            tokens = max(1, len(generated.split()))

    tps = round(tokens / elapsed, 2) if elapsed > 0 else 0.0
    entry = {
        "timestamp": _now(),
        "model": model_id,
        "max_new_tokens": max_new_tokens,
        "tokens": tokens,
        "seconds": round(elapsed, 3),
        "tokens_per_second": tps,
    }
    save_result(entry)
    return entry


def format_result(entry: dict[str, Any]) -> str:
    return (
        f"{entry['model']}: {entry['tokens_per_second']} tok/s "
        f"({entry['tokens']} tokens in {entry['seconds']}s)"
    )


def recent(limit: int = 5) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], load_results().get("results", [])[-limit:])
