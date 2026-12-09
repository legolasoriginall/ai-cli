# Plan: Make ai-cli a masterpiece

## Goal
Wire the existing P2P distributed network into the CLI as a first-class provider, add type hints, add HTTP tests for the web UI, and split the last oversized function. Result: a free AI cloud usable via `ai --provider distributed`, with a clean review gate.

## Scope
- Provider "distributed": route generation to a running `ai node` over HTTP.
- Type hints: `mcp_client.py`, `permissions.py`.
- Tests: `distributed_ai/web_ui.py` `/api/status` and inference endpoints.
- Refactor: split `scripts/bench_model.py::main()` and `bench_server_throughput()`.

## Affected files
- `ai_config.py` (add "distributed" to provider choices/defaults)
- `ai_launcher.py` (provider dispatch)
- `ai_helper.py` (new `distributed_generate` helper)
- `blockrun_provider.py`-style new module `distributed_provider.py`
- `mcp_client.py`, `permissions.py` (type hints)
- `distributed_ai/web_ui.py` (ensure /api/status tested)
- `scripts/bench_model.py` (split functions)
- `tests/test_distributed_webui.py` (new)

## Design decisions
1. **Transport**: HTTP to `http://127.0.0.1:8080` (node web port), endpoint `/api/infer` (POST). Fallback to localhost bootstrap.
2. **Config**: `provider=distributed`, `distributed_url` config key (default localhost:8080).
3. **Failover**: if node unreachable, fail with clear error; no silent fallback to paid/cloud.
4. **Type hints**: add PEP 484 hints to public functions; keep runtime behavior.
5. **Tests**: use aiohttp test client; mock node if not running.

## Tasks (ordered)
1. Add `distributed_url` to `ai_config.DEFAULTS`.
2. Create `distributed_provider.py` with `generate(prompt, model, system, history)` using urllib (no new deps).
3. Wire into `ai_helper._handle_generate` and `ai_launcher` provider choices.
4. Add `--provider distributed` to bash `ai` allowed choices.
5. Add type hints to `mcp_client.py` public functions.
6. Add type hints to `permissions.py` public functions.
7. Split `bench_model.main()` into `_parse_args`, `_run_bench`, `_print_results`.
8. Add `tests/test_distributed_webui.py` covering `/api/status`.
9. Update README with distributed provider usage.
10. Run full test suite + review_gate; push.

## Failure modes
- Node not running: return clear error "start with `ai node`".
- Network timeout: 30s default.
- Type-hint changes must not alter runtime.

## Validation
- `python3 -m pytest` all green.
- `python3 scripts/review_gate.py` no new violations.
- `bash -n ai`.
- Manual: `ai node --role worker &` then `ai --provider distributed "hi"`.

## Open questions
- Should distributed provider be default when a node is detected? (Recommend: opt-in only.)
- Auth between CLI and node? (Recommend: shared token via AI_NODE_TOKEN, optional.)
