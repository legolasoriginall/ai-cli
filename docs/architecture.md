# Architecture

ai-cli is a Linux AI assistant with three layers:

## Entry points

| Entry | Role |
|---|---|
| `ai` (bash) | Thin shim installed by `install.sh`; sources `env.sh`, then calls Python. |
| `ai_entry.py` | Console-script entry (`pip install` users); delegates to the `ai` launcher found next to it or in `/usr/local/bin`. |
| `ai_launcher.py` | Path/config resolution and argument parsing for the Python entry point. |
| `ai_helper.py` | Command dispatch: generate/chat/code/agent/linux/auto/swarm/serve/... |

## Providers

- **local** — `ai_engine.py` loads Hugging Face models (torch/transformers).
- **cloud** — `ai_client.py` talks to a running `ai_server.py` over HTTP.
- **free** — `free_ai.py` / provider modules (`blockrun_provider.py`,
  `lmstudio_provider.py`, `ollama_provider.py`, `opencode_provider.py`,
  `distributed_provider.py`) with failover in `ai_helper.py`.

## Server

`ai_server.py` serves `/generate`, `/generate/stream`, `/embeddings`,
`/health` with optional token auth (`AI_SERVER_TOKEN`) and rate limiting
(`AI_RATE_LIMIT_*`). Semantic caching lives in the same module.

## Distributed AI (`distributed_ai/`)

P2P network (`network.py`), coordinator (`coordinator.py`), sharding and
model registry (`sharding.py`), inference (`inference.py`), federated
learning (`federated.py`), encryption (`encryption.py`), marketplace
(`marketplace.py`), WebUI (`web_ui.py`), PWA assets (`pwa.py`), WebRTC
(`webrtc.py`), SDK (`sdk.py`), observability (`observability.py`) and
multimodal (`multimodal.py`, optional extras).

## Pentest tools

`pentest.py` is the engine; `pentest_probes.py` holds read-only header and
behavioural probes; `cli_pentest.py` is the CLI surface. All probes are
scope-gated and non-destructive.

## Quality gates

`scripts/review_gate.py` runs the same checks as CI per-check
(syntax/pyflakes/flake8/mypy/pytest/bash). CI (`.github/workflows/ci.yml`)
pins tool versions and runs lint/type checks **before** installing the
optional extras so results match the dev sandbox exactly. Coverage gate:
30% whole-tree (`--cov-fail-under=30`), baseline ~34%.
