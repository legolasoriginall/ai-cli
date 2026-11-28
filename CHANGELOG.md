# Changelog

All notable changes to this project are documented here.

## [2.0.0]
- Added `ai_utils.py` with pure, dependency-free helpers
- Added `--system` system-prompt support
- Added `--json` machine-readable output
- Backwards-compatible `TextIteratorStreamer` handling for transformers 4.x / 5.x
- Added `install.sh` one-command installer
- Added `requirements.txt`, `Makefile`, `.gitignore`
- Added GitHub Actions CI and unit tests

## [1.0.0]
- Initial release: generate, chat, agent, stream and execute modes
- Default model `Qwen/Qwen2.5-0.5B-Instruct`
- Bundled a copy of `llmfit`
