---
name: llmfit-advisor
description: Detect this machine's real hardware (RAM, CPU, GPU/VRAM) and pick a local model + quantization that actually fits, then configure `ai` to use it.
when_to_use: which model can I run; best model for my hardware; out of memory loading model; too slow; recommend a local model; what fits in my VRAM; model size
metadata:
  requires:
    bins: [ai]
    os: [linux]
---

# Local model advisor for ai-cli

`ai` ships with `Qwen/Qwen2.5-1.5B-Instruct` by default. That is a compromise:
it fits almost anywhere but is weak at longer reasoning and genuinely poor at
Persian. This skill replaces guessing with measurement.

## 1. Measure the machine

Prefer `llmfit` when it is installed (it has a benchmark-backed catalogue):

```bash
llmfit system --json
llmfit recommend --json --limit 5
```

Otherwise measure directly — the numbers that matter are RAM, CPU cores, and
whether a usable CUDA/Metal device exists:

```bash
free -h
nproc
lscpu | grep -E 'Model name|^CPU\(s\)|Thread'
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv 2>/dev/null || echo "no NVIDIA GPU"
```

## 2. Size the model, honestly

Rough rules for inference (weights only; add ~15–25% for KV cache and
activations):

| Precision | Bytes/param | 1.5B | 3B | 7B | 14B |
|---|---|---|---|---|---|
| fp32 | 4 | 6 GB | 12 GB | 28 GB | 56 GB |
| fp16 / bf16 | 2 | 3 GB | 6 GB | 14 GB | 28 GB |
| int8 | 1 | 1.5 GB | 3 GB | 7 GB | 14 GB |
| int4 | 0.5 | 0.8 GB | 1.5 GB | 3.5 GB | 7 GB |

Pick the largest model whose fp16 (or int8, on CPU) footprint fits in **about
half** of available RAM/VRAM — the rest is context, Python, and the page cache
you still want. On a CPU-only machine, expect roughly `tokens/s ≈ 5–15 / params_B`;
a 7B model on CPU is ~1–3 tok/s, which is unusable interactively.

## 3. Apply the decision

```bash
ai models                                    # free cloud models available
ai -m Qwen/Qwen2.5-3B-Instruct "test"        # try one without committing
ai config set model Qwen/Qwen2.5-3B-Instruct # make it the default
ai bench 64                                  # measure real tokens/second
ai doctor                                    # confirm CPU/RAM/CUDA detection
```

`ai bench` is the arbiter: if it reports under ~4 tok/s, step down a size
instead of waiting longer.

## 4. When local is the wrong answer

Say so, plainly:

- **Fluent Persian / long-form writing** → local 1.5B is not enough; use
  `ai --provider blockrun` or `ai --provider freellmapi` (free, no key) and accept
  that prompts leave the machine.
- **Sub-second latency on a phone or 2 GB VM** → nothing local will satisfy
  this; keep `--provider blockrun` or `--provider freellmapi`.
- **Privacy-critical** → local only, accept the quality ceiling, and disable
  cloud failover: `ai config set failover false`.

## 5. Loading problems

- `OutOfMemoryError` / killed by OOM: `dmesg -T | grep -i oom` to confirm, then
  come down one size or quantisation step.
- Very slow first token: that is the model download + load, not inference —
  `ai serve` once, then reuse the server (`ai serve` keeps it warm).
- `ModuleNotFoundError` in the venv → `ai doctor`, then
  `$(dirname $(command -v ai))/../lib/ai-cli/venv/bin/pip install <module>`.

## Report

Give the measured RAM/VRAM, the chosen model and *why* it fits, the expected
speed, and the exact `ai config set` command. State the trade-off you accepted
(quality vs privacy vs speed) in one sentence.
