# ai-cli Architecture

## Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           USER INTERFACE                                │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐   │
│  │  ai code    │  │  ai chat    │  │  ai agent   │  │  ai linux   │   │
│  │  (REPL)     │  │  (chat)     │  │  (ReAct)    │  │  (expert)   │   │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘   │
└─────────┼────────────────┼────────────────┼────────────────┼───────────┘
          │                │                │                │
          ▼                ▼                ▼                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        BASH LAUNCHER (ai)                               │
│  • Argument parsing, config loading, env resolution                     │
│  • Spawns Python helpers via subprocess                                 │
│  • Handles stdin/stdout piping                                          │
└────────────────────────────────┬────────────────────────────────────────┘
                                 │
          ┌──────────────────────┼──────────────────────┐
          ▼                      ▼                      ▼
┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
│ ai_launcher.py   │  │ ai_helper.py     │  │ ai_engine.py     │
│ (Python core)    │  │ (CLI operations) │  │ (Local model)    │
│                  │  │                  │  │                  │
│ • Config         │  │ • Sessions       │  │ • load_model()   │
│ • Paths          │  │ • Skills         │  │ • generate()     │
│ • Argparse       │  │ • Permissions    │  │ • Streaming      │
│ • Dispatch       │  │ • Pentest/WiFi   │  │ • Chat templates │
└──────────────────┘  └──────────────────┘  └──────────────────┘
                                 │
          ┌──────────────────────┼──────────────────────┐
          ▼                      ▼                      ▼
┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
│ ai_server.py     │  │ autopilot.py     │  │ code_agent.py    │
│ (HTTP server)    │  │ (Autonomous)     │  │ (Coding REPL)    │
│                  │  │                  │  │                  │
│ • /generate      │  │ • run_autopilot  │  │ • REPL loop      │
│ • /health        │  │ • Checkpoints    │  │ • Tool execution │
│ • Cache          │  │ • Verification   │  │ • Slash commands │
└──────────────────┘  └──────────────────┘  └──────────────────┘
                                 │
          ┌──────────────────────┼──────────────────────┐
          ▼                      ▼                      ▼
┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
│ permissions.py   │  │ audit.py         │  │ recover.py       │
│ (Path grants)    │  │ (JSONL log)      │  │ (Backup/Restore) │
└──────────────────┘  └──────────────────┘  └──────────────────┘
```

## Component Details

### 1. Bash Launcher (`ai`)
- **Entry point** - thin wrapper (`~40 lines`)
- Sources `env.sh` for Python path
- Executes `ai_launcher.py` or falls back to legacy logic
- Handles `--menu` for legacy numbered menu

### 2. Python Launcher Core (`ai_launcher.py`)
- **Single entry point** for all commands
- Argument parsing with `argparse`
- Config loading (file + env + CLI precedence)
- Path resolution (engine, helper, server, lib dir)
- Command dispatch to `ai_helper` functions

### 3. CLI Helper (`ai_helper.py`)
- **All Python-side operations** in one process
- Subcommands: `generate`, `guard`, `audit-shell`, `skills`, `pentest`, `wifi`, `config`, `memory`, `plugins`, `recover`, `perms`, `mcp`, `tools`, `free`, etc.
- Session management (save/load)
- Safety gates (`guard`, `audit-shell`)

### 4. Local Model Engine (`ai_engine.py`)
- **Lazy imports** - torch/transformers only when needed
- `load_model()` - loads AutoModel + tokenizer
- `generate_reply()` - shared by CLI and server
- Streaming via `TextIteratorStreamer`
- Chat templating via `apply_chat_template`

### 5. HTTP Server (`ai_server.py`)
- **ThreadingHTTPServer** on 127.0.0.1:8787
- Endpoints: `/health`, `/generate`, `/generate/batch`, `/generate/stream` (NDJSON token stream), `/embeddings` (L2-normalized vectors), `/cache`, `/shutdown`
- **Bearer token auth** (43-char, 0600 file)
- **Host validation** (DNS rebinding protection)
- LRU response cache
- Generation serialization lock
- **Request coalescing**: concurrent identical `POST /generate` requests (same payload) share one generation; followers reuse the leader's answer (invisible to clients except latency/compute savings)
- **Semantic cache (opt-in)**: `AI_SEMANTIC_CACHE=1` enables it (off by default); `AI_SEMANTIC_THRESHOLD` is the cosine threshold (default `0.99`); hits return `"cached": true` plus `"semantic": true`
- **Embeddings cache**: per-text LRU behind `POST /embeddings`, bounded by `AI_EMBED_CACHE_SIZE` (default `512`)

### 6. Autopilot (`autopilot.py`)
- **Autonomous loop**: plan → execute → observe → verify
- Checkpoint/resume (`~/.ai-cli/checkpoint.json`)
- Safety: permissions, dangerous command gate, audit log
- Verification: read-only check must pass
- Loop detection: 3× same error → stop

### 5. Coding Agent (`code_agent.py`)
- **Claude Code-style REPL**
- Tools: `read`, `list`, `grep`, `bash`, `write`, `edit`, `multiedit`, `apply_patch`, `batch`, `bg`, `jobs`, `schedule`, `webfetch`, `websearch`, `mcp`, `discover_tools`, `session_search`, `todo`
- Slash commands: `/help`, `/model`, `/provider`, `/cwd`, `/yes`, `/grant`, `/diff`, `/compact`, `/skills`, `/memory`, `/short`, `/clear`, `/resume`, `/exit`, `/review`, `/plan`, `/initiative`, `/poke`, `/swarm`, `/doctor`, `/models`, `/sessions`, `/session-search`, `/mcp`, `/websearch`, `/plugins`, `/theme`, `/hooks`
- Readline: history, autocomplete, reverse search (Ctrl+R)
- Evidence ledger: tracks verification commands, invalidates on edits
- Failure guard: 3× same error → stop
- **Parallel read-only tools**: consecutive read-only calls (`read`/`list`/`grep`/`discover_tools`/`jobs`/`session_search`) in one model reply execute in parallel (max 4 workers); user-visible output/event order is unchanged

### 6. Safety & Permissions
- **Path grants** (`permissions.py`): `ai grant <path> [read|write|all]`
- **Dangerous command matcher** (`autopilot.dangerous_reason`): catches wrappers, obfuscation, interpreters
- **Audit log** (`audit.py`): JSONL, 0600, redaction of secrets
- **Recovery** (`recover.py`): backup before every write, `ai protect`/`ai recover`

### 7. Skills System (`skills.py`)
- Discover: builtin + user + pip data dirs
- Front matter: name, description, when_to_use, metadata.requires
- `LOAD_SKILL <name>` - model loads full skill body
- `ai skills install <dir>` - copies to `~/.ai-cli/skills/`

### 8. Security Scanning
- **Pentest** (`pentest.py`): scope-gated, non-destructive
- **WiFi** (`wifi_pentest.py`): passive only, scope-gated
- **SSRF protection**: URL validation, no redirects, metadata blocking

### Vendored / companion projects
- **`llmfit/`**: vendored snapshot of the upstream llmfit Rust CLI + Python
  wrapper (files copied in-tree). Not part of the Python wheel.
- **`kilocode/`**: the official [Kilo Code](https://github.com/Kilo-Org/kilocode)
  repository as a **git submodule**, pinned to a commit on its `v2` branch
  (upstream's active development line; `main` no longer takes new features).
  It is a companion codebase, not a dependency of ai-cli: it is excluded from
  the wheel (`py-modules` lists modules explicitly), from pytest/mypy scope,
  and from `scripts/review_gate.py` (`SKIP_DIRS`, same as `llmfit/`). CI does
  not fetch it. Fetch or update it explicitly:

  ```sh
  git submodule update --init --depth 1 kilocode   # first fetch (~200 MB tree)
  git submodule update --remote kilocode           # move pin to latest v2
  ```

## Data Flow

```
User types "ai code 'fix bug'"
         │
         ▼
Bash launcher (ai) sources env.sh
         │
         ▼
Exec: python3 ai_launcher.py code "fix bug"
         │
         ▼
ai_launcher.py: parse args → build config → dispatch to ai_helper.code_agent_entry()
         │
         ▼
ai_helper.code_agent_entry() → code_agent.run_code_agent()
         │
         ▼
code_agent: State init → load_resume() → build context → REPL loop
         │
         ▼
Model generates tool call (read/write/bash/etc.)
         │
         ▼
execute() → tool function → permission gate → audit log → result
         │
         ▼
Result fed back to model → next turn
         │
         ▼
On exit: persist() → save_session()
```

## Security Boundaries

```
┌────────────────────────────────────────────────────────────┐
│                    TRUST BOUNDARIES                        │
├────────────────────────────────────────────────────────────┤
│  User Input (untrusted)                                    │
│       │                                                    │
│       ▼                                                    │
│  Model Output (untrusted) ──► Parser/Extractor             │
│       │                                                    │
│       ▼                                                    │
│  Safety Gates (trusted)                                    │
│  • dangerous_reason()  ──► blocks/flags                    │
│  • permissions.check_command() ──► path grants             │
│  • confirm dangerous (--yes to skip)                       │
│       │                                                    │
│       ▼                                                    │
│  Execution (semi-trusted)                                  │
│  • subprocess.run(shell=True, timeout=120)                 │
│  • audit.record()  ──► 0600 JSONL                          │
│       │                                                    │
│       ▼                                                    │
│  OS Kernel (hard boundary)                                 │
└────────────────────────────────────────────────────────────┘
```

## Configuration Precedence

```
CLI flags (highest)
    │
    ▼
Environment variables (AI_MODEL, AI_PROVIDER, etc.)
    │
    ▼
Config file (~/.ai-cli.json)
    │
    ▼
Built-in defaults (lowest)
```

## File Locations

| Component | Path |
|-----------|------|
| Config | `~/.ai-cli.json` |
| Sessions | `~/.local/share/ai-cli/sessions/*.json` |
| Audit log | `~/.ai-cli/audit.jsonl` |
| Permissions | `~/.ai-cli/permissions.json` |
| Skills (user) | `~/.ai-cli/skills/` |
| Skills (builtin) | `<install>/lib/ai-cli/skills/` |
| Server token | `~/.cache/ai-cli/server.token` |
| Server PID | `~/.cache/ai-cli/server.pid` |
| Checkpoints | `~/.ai-cli/checkpoint.json` |
| Backups | `~/.ai-cli/backups/` |
| Model cache | `~/.cache/huggingface/` |

## Extending

### Add a new tool
1. Add tool function in `code_agent.py` (`tool_<name>`)
2. Register in `execute()` dispatch
3. Add to `CODE_SYSTEM` prompt
4. Add slash command if needed (`/name` in `apply_slash`)

### Add a new cloud provider
1. Create `new_provider.py` with `generate(prompt, model, system, history, session)`
2. Add to `ai_helper._generate_cloud()`
3. Update launcher `--provider` choices

### Add a new skill
```
~/.ai-cli/skills/my-skill/
  SKILL.md          # front matter + instructions
  scripts/          # optional helper scripts
```
Run `ai skills install ~/.ai-cli/skills/my-skill`

## Performance Notes

- **Cold start**: ~2-10s (model load), <0.2s (Python helper)
- **Warm generation**: ~50-200 tok/s on CPU
- **Server mode**: eliminates repeated model load
- **Cache**: LRU response cache avoids duplicate work
- **Lazy imports**: torch/transformers only loaded on demand