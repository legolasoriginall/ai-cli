#!/usr/bin/env python3
"""Benchmark model loading and generation performance.

Measures:
- Cold start model loading time
- Warm generation latency (tokens/sec)
- First token latency (TTFT)
- Memory usage
- Concurrent request handling

Usage:
    python3 scripts/bench_model.py --model Qwen/Qwen2.5-1.5B-Instruct --tokens 100 --runs 5
    python3 scripts/bench_model.py --compare Qwen/Qwen2.5-1.5B-Instruct Qwen/Qwen2.5-3B-Instruct
"""

import argparse
import gc
import json
import os
import sys
import time
import threading
import subprocess
from pathlib import Path
from statistics import mean, median, stdev

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    import torch
except ImportError:
    print("torch not available; skipping local model benchmarks")
    torch = None


def measure_memory():
    """Return current process memory in MB."""
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # MB on Linux
    except Exception:
        return 0


def bench_model_loading(model_id: str, runs: int = 3) -> dict:
    """Benchmark cold model loading."""
    if torch is None:
        return {"error": "torch not available"}

    times = []
    mem_usage = []

    for i in range(runs):
        gc.collect()
        torch.cuda.empty_cache() if torch.cuda.is_available() else None

        mem_before = measure_memory()
        start = time.perf_counter()

        from ai_engine import load_model
        model = load_model(model_id, progress=False)

        elapsed = time.perf_counter() - start
        mem_after = measure_memory()

        times.append(elapsed)
        mem_usage.append(mem_after - mem_before)

        # Clean up
        del model
        gc.collect()
        torch.cuda.empty_cache() if torch.cuda.is_available() else None

    return {
        "model": model_id,
        "runs": runs,
        "load_time": {
            "mean": mean(times),
            "median": median(times),
            "stdev": stdev(times) if len(times) > 1 else 0,
            "min": min(times),
            "max": max(times),
            "all": times,
        },
        "memory_delta_mb": {
            "mean": mean(mem_usage),
            "max": max(mem_usage),
        },
    }


def bench_generation(model_id: str, prompt: str, max_tokens: int = 100, runs: int = 5) -> dict:
    """Benchmark token generation speed."""
    if torch is None:
        return {"error": "torch not available"}

    from ai_engine import load_model
    model = load_model(model_id, progress=False)

    # Warmup
    _ = model.complete([{"role": "user", "content": "hi"}], 10, 0.0, 1.0)

    ttft_times = []
    total_times = []
    token_counts = []

    for _ in range(runs):
        gc.collect()

        start = time.perf_counter()
        first_token_time = None
        tokens_generated = 0

        def stream_callback(token: str):
            nonlocal first_token_time, tokens_generated
            if first_token_time is None:
                first_token_time = time.perf_counter()
            tokens_generated += 1

        text = model.complete(
            [{"role": "user", "content": prompt}],
            max_tokens, 0.7, 0.95
        )

        total_time = time.perf_counter() - start
        if first_token_time:
            ttft = first_token_time - start
        else:
            ttft = total_time

        tokens = len(text.split())  # rough token count
        ttft_times.append(ttft)
        total_times.append(total_time)
        token_counts.append(tokens)

    del model
    gc.collect()

    return {
        "model": model_id,
        "prompt_tokens": len(prompt.split()),
        "max_tokens": max_tokens,
        "runs": runs,
        "ttft_ms": {
            "mean": mean(ttft_times) * 1000,
            "median": median(ttft_times) * 1000,
            "stdev": stdev(ttft_times) * 1000 if len(ttft_times) > 1 else 0,
        },
        "total_time_s": {
            "mean": mean(total_times),
            "median": median(total_times),
        },
        "tokens_per_sec": {
            "mean": mean(t / tc if tc else 0 for t, tc in zip(total_times, token_counts)),
            "median": median(t / tc if tc else 0 for t, tc in zip(total_times, token_counts)),
        },
        "tokens_generated": {
            "mean": mean(token_counts),
        },
    }


def _start_bench_server(model_id: str):
    """Start ai_server.py and return (process, port)."""
    server_proc = subprocess.Popen(
        [sys.executable, str(ROOT / "ai_server.py"),
         "--model", model_id, "--port", "0"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    time.sleep(10)
    # Simplified port handling; default port.
    port = 8787
    return server_proc, port


def _run_server_requests(url: str, prompt: str, max_tokens: int,
                        concurrent: int, duration: int) -> tuple[list, int]:
    """Run concurrent requests for duration; return (latencies, errors)."""
    results = []
    errors = 0
    lock = threading.Lock()

    def make_request():
        nonlocal errors
        payload = json.dumps({
            "prompt": prompt,
            "max_new_tokens": max_tokens,
            "temperature": 0.7,
            "top_p": 0.95,
        }).encode()
        start = time.perf_counter()
        try:
            req = urllib_request(url, payload)
            with req:
                pass
            elapsed = time.perf_counter() - start
            with lock:
                results.append(elapsed)
        except Exception:
            with lock:
                nonlocal errors
                errors += 1

    start_time = time.perf_counter()
    threads = []
    while time.perf_counter() - start_time < duration:
        for _ in range(concurrent):
            t = threading.Thread(target=make_request)
            t.start()
            threads.append(t)
        for t in threads:
            t.join(timeout=5)
        threads.clear()

    return results, errors


def urllib_request(url: str, payload: bytes):
    import urllib.request

    req = urllib.request.Request(url, data=payload,
                                headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=30)


def _stop_bench_server(server_proc) -> None:
    server_proc.terminate()
    try:
        server_proc.wait(timeout=5)
    except Exception:
        server_proc.kill()


def bench_server_throughput(model_id: str, prompt: str, max_tokens: int,
                           concurrent: int, duration: int) -> dict:
    """Benchmark server throughput with concurrent requests."""
    server_proc, port = _start_bench_server(model_id)
    url = f"http://127.0.0.1:{port}/generate"

    try:
        results, errors = _run_server_requests(url, prompt, max_tokens,
                                             concurrent, duration)
        return {
            "model": model_id,
            "concurrent": concurrent,
            "duration_s": duration,
            "total_requests": len(results) + errors,
            "successful": len(results),
            "errors": errors,
            "requests_per_sec": len(results) / duration if duration > 0 else 0,
            "latency_ms": {
                "mean": mean(results) * 1000 if results else 0,
                "median": median(results) * 1000 if results else 0,
                "p95": sorted(results)[int(len(results) * 0.95)] * 1000 if results else 0,
            } if results else {},
        }
    finally:
        _stop_bench_server(server_proc)


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Benchmark model performance")
    parser.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct", help="Model to benchmark")
    parser.add_argument("--compare", nargs="+", help="Compare multiple models")
    parser.add_argument("--tokens", type=int, default=100, help="Max tokens to generate")
    parser.add_argument("--runs", type=int, default=5, help="Number of runs")
    parser.add_argument("--load-runs", type=int, default=3, help="Model load benchmark runs")
    parser.add_argument("--prompt", default="Explain how to use tar command with examples.", help="Prompt for generation")
    parser.add_argument("--server", action="store_true", help="Run server throughput test")
    parser.add_argument("--concurrent", type=int, default=4, help="Concurrent requests for server test")
    parser.add_argument("--duration", type=int, default=30, help="Duration for server test (seconds)")
    parser.add_argument("--output", help="Output JSON file")
    return parser.parse_args(argv)


def _run_bench(args):
    results = {}
    models = args.compare if args.compare else [args.model]
    for model in models:
        print(f"\n{'='*60}")
        print(f"Benchmarking: {model}")
        print(f"{'='*60}")

        model_results = {}

        print("  Loading model...")
        load_result = bench_model_loading(model, args.load_runs)
        model_results["load"] = load_result
        print(f"    Load time: {load_result.get('load_time', {}).get('mean', 'N/A'):.2f}s" if isinstance(load_result.get('load_time', {}).get('mean'), (int, float)) else f"    Load time: {load_result.get('load_time', {}).get('mean', 'N/A')}")

        print("  Generating tokens...")
        gen_result = bench_generation(model, args.prompt, args.tokens, args.runs)
        model_results["generation"] = gen_result
        print(f"    TTFT: {gen_result.get('ttft_ms', {}).get('mean', 'N/A')}")
        print(f"    Tokens/sec: {gen_result.get('tokens_per_sec', {}).get('mean', 'N/A')}")

        if args.server:
            print("  Server throughput...")
            server_result = bench_server_throughput(model, args.prompt, args.tokens, args.concurrent, args.duration)
            model_results["server"] = server_result
            print(f"    Req/sec: {server_result.get('requests_per_sec', 'N/A')}")

        results[model] = model_results
    return results


def _print_results(results, args):
    if args.output:
        with open(args.output, "w") as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to {args.output}")
    else:
        print(f"\n{json.dumps(results, indent=2)}")


def main(argv=None):
    args = _parse_args(argv)
    results = _run_bench(args)
    _print_results(results, args)


if __name__ == "__main__":
    main()