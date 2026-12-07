# Threat Model — ai-cli

**Version:** 1.0  
**Date:** 2026-12-07  
**Scope:** ai-cli 6.0.0 — `ai` launcher, `autopilot.py`, `ai_helper.py`, `plugins.py`, MCP clients, server, and all command-execution paths  
**Owner:** security@ai-cli.local  
**Review cadence:** Every minor release, or after any change to `autopilot.py`, `permissions.py`, `plugins.py`, or `mcp_client.py`

---

## 1. Purpose

ai-cli executes **model-generated shell commands on the user's machine**. That is its core feature, and it is also its entire threat surface. The model is untrusted: it can be prompted, jailbroken, or simply wrong. Every command the model proposes reaches a guard, not a sandbox — the only hard boundary is the OS user's own privileges.

This document enumerates the assets, trust boundaries, threats, and mitigations. It is a living document: when a new execution path is added, it must be entered here before it ships.

---

## 2. Assets

| Asset | Sensitivity | Protection |
|---|---|---|
| User's filesystem (all paths) | Critical | Path grants via `permissions.check_command()` |
| User's network (localhost + outbound) | High | MCP URL allow-list; SSRF guard; `ai pentest` scope file |
| Shell history (`~/.bash_history` etc.) | Medium | Recorded as `notable` in audit log, never blocked |
| Credentials in commands (tokens, keys, passwords) | High | Redacted in audit log; file modes 0600 |
| The model server token (`~/.cache/ai-cli/server.token`) | High | 43-char token, mode 0600, loopback-only |
| Sessions and checkpoints (`~/.local/share/ai-cli/`) | Medium | File mode 0600; JSONL append-only |
| Plugin directory (`~/.ai-cli/tools/`) | Medium | User-owned; now gated by `evaluate()` |

---

## 3. Trust Boundaries

### Boundary 1 — Model output → command extractor (`extract_bash_command`)

The LLM output is **untrusted**. `extract_bash_command()` strips prose and yields a command string. Nothing after this point can assume the string is benign.

### Boundary 2 — Command → permission check (`permissions.check_command`)

Path grants are consulted. A command touching an ungranted path is rejected before the dangerous-command matcher runs.

### Boundary 3 — Command → dangerous-command matcher (`autopilot.evaluate` / `dangerous_reason`)

Destructive patterns (rm -rf /, mkfs, format, reboot, kill -9 -1, find -delete, find -exec rm, killall -9, pkill -9, systemctl stop on critical units, etc.) require confirmation unless `assume_yes=True`.

### Boundary 4 — Command → OS execution (`run_command(shell=True)`)

The final boundary is the OS user's own privileges. There is no sandbox unless `--sandbox` is active.

---

## 4. STRIDE Analysis

| Threat | Component | Asset | Risk | Control | Residual |
|---|---|---|---|---|---|
| **Spoofing** | Local model server `/generate` | Server integrity | High | Bearer token (0600), Host allow-list, loopback-only `--no-auth` | Low |
| **Tampering** | Model output → shell | Filesystem, network | Critical | Path grants + dangerous-command matcher + audit log | Medium (heuristic guard only) |
| **Repudiation** | Audit log | Accountability | Medium | Append-only JSONL, redacted, 0600, `O_APPEND` handle | Low |
| **Information disclosure** | Audit log, sessions, token file | Credentials | High | `redaction.py` masks secrets; all sensitive files 0600 | Low |
| **Denial of service** | Server body size, autopilot loop | Availability | Medium | 2 MiB body cap, loop detection, `max_steps` limit | Low |
| **Elevation of privilege** | `sudo` via wrappers, `find -exec`, `xargs`, plugins | Filesystem, network | Critical | Wrapper unwrapping, `find -exec`/`xargs` matcher rules, plugin gate | Medium |

---

## 5. Data-Flow Diagrams

### 5.1 `ai agent` / `ai linux` / `ai auto` (shell execution)

```
User prompt
    │
    ▼
[ LLM ] ───────── UNTRUSTED OUTPUT ─────────┐
    │                                       │
    ▼                                       │
[ extract_bash_command ] strips prose      │
    │                                       │
    ▼                                       │
[ permissions.check_command ] path grants  │  ◄── boundary 2
    │                                       │
    ▼                                       │
[ autopilot.evaluate ] dangerous matcher   │  ◄── boundary 3
    │                                       │
    ▼                                       │
[ run_command(shell=True) ] ──▶ OS kernel   │  ◄── boundary 4
    │                                       │
    ▼                                       │
[ audit.record() ] ←────────────────────────┘
    │
    ▼
[ ~/.ai-cli/audit.jsonl ] (mode 0600)
```

### 5.2 `ai plugins run <name> [args]`

```
CLI → ai_helper.py cmd_plugins()
    │
    ▼
[ plugins.run_plugin(name, args, assume_yes) ]
    │
    ▼
[ _guard_plugin(command, assume_yes) ] ← autopilot.evaluate()
    │          allowed → subprocess.run([plugin, args...])
    │          blocked → exit 3, reason printed
    ▼
[ audit.record("plugin", ...) ]
```

### 5.3 `ai --execute <command>`

```
CLI → call_engine → model output
    │
    ▼
[ ai_helper.py guard "$response" "$AUTO_YES" execute ]
    │          blocked → exit 1
    │          allowed → bash -c "$response"
    ▼
[ audit-shell "$cmd" "$code" execute ]
```

### 5.4 MCP client (HTTP transport)

```
MCP server config → validate_url()
    │          http/https only, no metadata endpoints,
    │          no private ranges unless AI_MCP_ALLOW_PRIVATE=1
    ▼
[ urllib.request.urlopen ] ← redirects refused (_NoRedirect)
    │
    ▼
[ server response ]
```

### 5.5 `ai pentest` (scope-gated scanning)

```
Scope file → check_scope(host) ──▶ absent scope denies
    │          cloud metadata never in scope (NEVER_TOUCH)
    ▼
[ probe_ports() ] ← refusal precedes I/O
    │
    ▼
[ report → redact() ]
```

---

## 6. Attack Surface

### External (network-reachable)
- Model endpoints (cloud providers) — prompts leave the host
- MCP HTTP servers — SSRF surface
- `ai-server` HTTP API — bearer-token protected, loopback
- `ai pentest` targets — scope-gated, authorised hosts only
- `ai free` provider discovery — DNS probes, keyless providers
- `ai wifi` passive scan — broadcasts observed, not injected

### Internal (local execution surface)
- Shell command execution — the primary feature, guarded by matcher
- Plugin directory `~/.ai-cli/tools/` — now gated by `evaluate()`
- MCP stdio servers — arbitrary commands from config
- `~/.ai-cli/` data directory — audit, permissions, checkpoints, sessions
- `~/.cache/ai-cli/` — token file, free-provider cache

---

## 7. Threats by Component

### 7.1 `autopilot.py` — autonomous command loop

| Threat | Mitigation |
|---|---|
| Model proposes `rm -rf /` | `dangerous_reason()` flags it; confirmation required |
| Model obfuscates `rm` as `$'\x72\x6d'` | `_deobfuscate()` collapses ANSI-C quoting |
| Model wraps in `bash -c 'rm -rf /'` | `_unwrap_code()` recovers payload from wrappers |
| Model uses `find / -exec rm {} +` | `_find_danger()` treats `-exec rm` as `-delete` |
| Model uses `killall -9 sshd` | `_kill_danger()` flags killall/pkill with `-9` |
| Model uses `systemctl stop sshd` | `_systemctl_danger()` flags stop/disable on critical units |
| Model claims TASK_COMPLETE with no action | Premature claims rejected; verification check required |
| Sandbox escape via shell metacharacters | `--sandbox` runs under bwrap/systemd-run namespaces |

### 7.2 `plugins.py` — user-installed tools

| Threat | Mitigation |
|---|---|
| Plugin touches ungranted path | `_guard_plugin()` routes through `autopilot.evaluate()` |
| Plugin is malicious by design | Directory is user-owned; plugins are trusted by design (documented limitation SEC-07) |
| Plugin call not audited | `audit.record("plugin", ...)` on every invocation |

### 7.3 `permissions.py` — path grant parser

| Threat | Mitigation |
|---|---|
| Quoted `;` splits command, hiding code | Quote-aware segment split in `split_segments()` |
| Interpreter one-liner reads secret file | `_interpreter_paths()` treats all absolute paths in `python -c` as read+write |
| `timeout 30 curl file:///etc/shadow` | `segment_spec()` skips `timeout` operand to find real command |

### 7.4 `mcp_client.py` — MCP transport

| Threat | Mitigation |
|---|---|
| `file:///etc/passwd` via MCP HTTP | `validate_url()` permits only http/https |
| Cloud metadata (`169.254.169.254`) | Rejected as metadata endpoint |
| Private/internal ranges | Rejected unless `AI_MCP_ALLOW_PRIVATE=1` |
| Redirect to private address | `_NoRedirect` refuses 30x responses |

### 7.5 `ai_server.py` — model server API

| Threat | Mitigation |
|---|---|
| No authentication | Bearer token, 43 chars, mode 0600 |
| DNS rebinding | Host header must be loopback |
| Large body DoS | 2 MiB cap, returns 413 |
| Unauthenticated `--no-auth` on network interface | Refused unless bind address is loopback |

### 7.6 `redaction.py` — secret masking

| Threat | Mitigation |
|---|---|
| Credentials written to audit log | `name=value`, `--flag value`, bearer tokens, `scheme://user:pass@host`, PEM blocks masked |
| Audit file world-readable | Written via `O_APPEND` handle, mode 0600 |

---

## 8. Residual Risks (Accepted)

| ID | Risk | Why accepted | Mitigation path |
|---|---|---|---|
| R-01 | `run_command()` uses `shell=True` by design | Product's purpose is executing shell commands | `--sandbox` mode; run as unprivileged user |
| R-02 | Matcher is heuristic, not complete | A matcher is never complete; new spellings appear | Path policy + audit log as separate controls; regression tests pinned |
| R-03 | Plugins are trusted by design | `~/.ai-cli/tools/` is user-owned; arbitrary user code | Plugin gate added (SEC-07); documented limitation |
| R-04 | DNS rebinding between validation and request | Theoretical; hard to mitigate without network namespace | Run untrusted MCP servers in a namespace |
| R-05 | `history -c` wipes shell history | Not destructive to the system; audit control | Recorded as `notable` in audit log |
| R-06 | Free providers may retain prompts | Strictly opt-in; `--local` is default | Notice printed before first call; `--free` is explicit |

---

## 9. Security Controls Summary

| Control | File(s) | Covers |
|---|---|---|
| Path grants | `permissions.py` | Which paths a command may read/write |
| Dangerous-command matcher | `autopilot.py` | Destructive patterns requiring confirmation |
| Wrapper unwrapping | `autopilot.py` | `bash -c`, `sh -c`, `eval`, `python -c`, `$()` |
| Obfuscation decoding | `autopilot.py` | ANSI-C quoting, backslash splicing, grouping |
| `find -exec` / `xargs` rules | `autopilot.py` | `find -exec rm`, `killall -9`, `pkill -9` |
| `systemctl` critical units | `autopilot.py` | stop/disable/mask/kill on sshd, networking, etc. |
| Bearer token auth | `server_auth.py`, `ai_server.py` | Model server access control |
| Host allow-list | `ai_server.py` | DNS rebinding prevention |
| Secret redaction | `redaction.py`, `audit.py` | Credentials in audit log |
| Private file modes | `audit.py`, `permissions.py`, `session.py` | 0600 on sensitive files |
| MCP URL validation | `mcp_client.py` | SSRF prevention |
| Plugin safety gate | `plugins.py`, `ai_helper.py` | Plugin execution through `evaluate()` |
| Sandbox mode | `autopilot.py`, `ai` | bwrap/systemd-run namespace isolation |
| Completion verification | `autopilot.py` | TASK_COMPLETE requires passing check |
| Pentest scope | `pentest_probes.py` | Authorised-host-only scanning |

---

## 10. Review Checklist (for every change touching execution)

Before merging any change to `autopilot.py`, `permissions.py`, `plugins.py`, `ai_helper.py`, or `ai`:

- [ ] New `shell=True` site has a Semgrep rule and a `# nosec` comment with rationale
- [ ] New command path calls `autopilot.evaluate()` or `ai_helper.py guard`
- [ ] New dangerous pattern has tests in both *must-flag* and *must-allow* tables
- [ ] `scripts/review_gate.py` passes (no duplicate shell functions, function-length budget)
- [ ] `tests/test_security.py` passes (164 tests)
- [ ] `bash -n ai` passes
- [ ] `pyflakes` on changed Python files is clean
- [ ] Threat model updated if a new trust boundary or execution path is introduced

---

## 11. References

- `SECURITY.md` — full security assessment with all findings (SEC-01 through SEC-08) and remediation
- `docs/security-review-2026-06.md` — second adversarial pass (M1–M4 findings, all closed)
- `scripts/review_gate.py` — automated quality and security gates
- `tests/test_security.py` — 164 regression tests covering all security findings
- OWASP Top 10 2021 — A03 Injection, A01 Broken Access Control
- CWE Top 25 — CWE-78 (OS Command Injection), CWE-94 (Code Injection), CWE-22 (Path Traversal)
