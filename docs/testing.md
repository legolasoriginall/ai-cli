# Testing

```bash
python3 -m pytest tests/ -q                                   # full suite
python3 scripts/review_gate.py                                # all CI checks
python3 scripts/review_gate.py flake8 mypy                    # selected checks
python3 -m pytest tests/ -q --cov=. --cov-report=term-missing # coverage
make coverage                                                 # same, with 30% gate
```

## Layout

- `tests/test_ai_*.py` — config, engine, helper, launcher, entry, server.
- `tests/test_*` (distributed) — coordinator, network, sharding, node,
  inference, federated, encryption, marketplace, incentives, observability,
  web_ui, webrtc, pwa, sdk, multimodal.
- `tests/test_cli_utils.py`, `tests/test_router.py`, `tests/test_bench.py` —
  utilities.
- `tests/test_pentest_probes.py` — pure header probes (no network).
- `tests/test_e2e_webui_marketplace.py` — publish → registry → WebUI e2e.

## Rules

- Tests must pass with **no optional extras installed** (the review-gate
  `pytest` check runs the unit suites only). Multimodal tests use real
  Pillow/librosa/opencv when present and skip cleanly otherwise.
- No network in tests: mock `_fetch`/HTTP instead of calling real hosts.
- CI runs lint/type checks before installing extras, so local results
  (no extras) match CI exactly. Tool versions are pinned in
  `.github/workflows/ci.yml`.
- Coverage gate is 30% whole-tree; raise it as coverage grows.
