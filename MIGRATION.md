# Migration Guide

Guide for upgrading between major versions of ai-cli.

---

## v6.x → v6.0 (current)

### Breaking changes

| Area | Before | After | Action needed |
|------|--------|-------|---------------|
| **Skill catalogue caching** | Re-generated on every `ai` invocation | Persistent cache in `~/.cache/ai-cli/skills_catalogue.txt` | None (auto-migrates). Delete cache file to force refresh. |
| **Agent loops** | `run_agent` and `run_linux_agent` separate | Unified `run_agent_loop()` | None (internal). Custom scripts using internals may need update. |
| **Lazy model imports** | `torch`/`transformers` imported at module load | Imported on first use inside functions | None. Cold-start faster for non-model commands. |
| **Type hints** | Minimal | Added to `permissions.py`, `memory.py` | None. `mypy --strict` now runs in CI. |

### New features

- `ai skills dirs-raw` — machine-readable skill directories (for tooling)
- `ai code --json` / `--ndjson` — machine-readable event stream
- Persistent skill catalogue cache (survives restarts)
- `build_generator` timeout (120s) prevents hangs

### Config changes

No breaking config changes. New optional keys:

```json
{
  "features": {
    "auto_poke": false
  }
}
```

---

## v5.x → v6.x

### Major additions in v6

| Feature | Description |
|---------|-------------|
| **Evidence ledger** | Every check command (`pytest`, `pyflakes`, etc.) recorded with repo fingerprint; edits invalidate stale evidence |
| **Repeated-failure guard** | Same command failing 3× stops loop with "change approach" message |
| **`apply_patch` tool** | Unix patch format support (create/delete/update files in one call) |
| **AlphaCode hooks** | Lifecycle hooks: `turn_start`, `pre_tool`, `post_tool`, `turn_end` |
| **Scheduled tasks** | `ai schedule create "task" --every-minutes 1440` |
| **Self-review** | `/review` reads `git diff`, asks model to critique |
| **Auto-poke** | Optional: agent continues 1-2 steps after "Remaining:" reported |

### Config migration (v5 → v6)

Add to `~/.ai-cli.json`:

```json
{
  "hooks": {
    "turn_start": [],
    "pre_tool": [],
    "post_tool": [],
    "turn_end": [],
    "pre_tool_timeout_ms": 5000
  },
  "features": {
    "auto_poke": false
  }
}
```

### Breaking changes

| Area | Change |
|------|--------|
| **`ai code` REPL** | New internal commands: `/plan`, `/review`, `/initiative`, `/compact`, `/todo`, `/skills`, `/memory`, `/swarm`, `/doctor`, `/models`, `/sessions`, `/session-search`, `/mcp`, `/websearch`, `/plugins` |
| **Evidence tracking** | Edit tools (`write`, `edit`, `multiedit`, `apply_patch`) invalidate related evidence |
| **Permissions** | Path grants now enforced for `ai code` tools (was only `ai auto`) |

---

## v4.x → v5.x

### Major additions in v5

| Feature | Description |
|---------|-------------|
| **`ai code` REPL** | Claude Code-style interactive agent |
| **`ai auto`/`ai do`** | Fully autonomous with checkpoints |
| **Free provider failover** | Auto-discover keyless models (`ai free`) |
| **Scope-gated pentest** | `ai pentest` with mandatory scope file |
| **WiFi assessment** | `ai wifi` passive scan with scope |
| **Persistent memory** | `ai memory add/list/search` |

### Config migration (v4 → v5)

```json
{
  "provider": "local",
  "model": "Qwen/Qwen2.5-1.5B-Instruct",
  "temperature": 0.7,
  "max_tokens": 300,
  "agent_max_iter": 10,
  "failover": true
}
```

### Breaking changes

| Area | Change |
|------|--------|
| **Launcher** | `./run` now enters `ai code` directly (menu via `./run --menu`) |
| **Server auth** | Bearer token required (created automatically) |
| **Audit log** | `~/.ai-cli/audit.jsonl` mode 0600, secrets redacted |
| **MCP** | URL validation (SSRF protection), no redirects followed |

---

## General upgrade steps

```bash
# 1. Pull latest
git pull origin main

# 2. Re-run installer (updates venv, skills, env.sh)
bash install.sh

# 3. Re-run wizard if config changed
ai init

# 4. Verify
ai doctor
ai --version
```

---

## Rollback

If something breaks:

```bash
# Revert to previous version
git checkout <previous-tag>
bash install.sh

# Or restore config from backup
cp ~/.ai-cli.json.bak ~/.ai-cli.json
```

---

## Support

- Issues: https://github.com/legolasoriginall/ai-cli/issues
- Security: See [SECURITY.md](SECURITY.md)
- Contributing: See [CONTRIBUTING.md](CONTRIBUTING.md)