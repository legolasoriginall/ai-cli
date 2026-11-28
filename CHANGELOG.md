# Changelog

All notable changes to this project are documented here.

## [2.1.0]
- Added `ai linux <task>` — Linux Expert Agent mode
- Added `linux_expert.py` with system probing, man/help lookup and expert system prompt
- Agent auto-detects host distro, kernel, arch and available tools
- Agent fetches command documentation on demand for informed decisions
- Added 7 unit tests for Linux expert module (14 tests total)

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
