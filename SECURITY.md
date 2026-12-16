# Security Assessment — ai-cli

**Assessment date:** 2026-06-10
**Scope:** `ai-cli` 6.2.0 — the `ai` launcher, all Python modules, installer, MCP/plugin integrations
**Method:** Manual secure code review (OWASP Top 10 / CWE Top 25), threat modelling of trust boundaries, and proof-of-concept verification of every finding before remediation.

> **Disclaimer.** This is a defensive review of our own codebase. It is not a penetration test of a deployed system, and it does not replace an independent third-party audit. Findings were confirmed with local proof-of-concept inputs only.

---

## 1. Executive summary

The product executes model-generated shell commands on the user's machine, so the security model depends entirely on two controls: the **dangerous-command matcher** and the **path permission parser**. Both had gaps that a moderately creative model output — or a malicious prompt — could walk straight through.

| Severity | Count | Status |
|---|---|---|
| Critical | 2 | Fixed |
| High | 2 | Fixed |
| Medium | 2 | Fixed |
| Low | 2 | Fixed |
| Informational | 3 | Documented |

**Most important finding:** `bash -c 'rm -rf /'` was not recognised as destructive. A single wrapper token defeated the entire confirmation gate, which means the "dangerous command" prompt could be skipped for essentially any payload.

All eight findings are remediated and covered by **115 regression tests** (`tests/test_security.py`). Total suite: **345 tests passing**.

A second adversarial pass — writing *new* bypass attempts after the fixes were in place, rather than re-running the ones I had already patched — found **six further gaps** in the first version of the matcher (`r''m`, `\rm`, `$'\x72\x6d'`, `(rm …)`, `timeout 5 rm …`, `xargs -I{} rm …`). Those are now closed and pinned too. This is the single most useful lesson from the assessment: a matcher validated only against the cases it was written for will look complete and still be bypassable.

---

## 2. Threat model

### Architecture and trust boundaries

```
User prompt
    │
    ▼
[ local model / cloud model ]  ──── UNTRUSTED OUTPUT ────┐
    │                                                     │
    ▼                                                     │
[ extract_bash_command ]  strips prose, yields a command  │
    │                                                     │
    ▼                                                     │
[ permissions.check_command ]   path grants               │  ◄── boundary 1
    │                                                     │
    ▼                                                     │
[ dangerous_reason ]  destructive-command matcher         │  ◄── boundary 2
    │                                                     │
    ▼                                                     │
[ run_command(shell=True) ]  ─────────────────────────────┘
    │
    ▼
[ OS kernel ]   real boundary (user's own privileges)
```

The model output crosses a trust boundary. Everything after it is a *guard*, not a sandbox: the only hard boundary is the OS user's own permissions. That framing drives the severity ratings below — a guard bypass is serious precisely because there is no second line of defence.

### STRIDE analysis

| Threat | Component | Risk | Control |
|---|---|---|---|
| **Spoofing** | Local model server `/generate` | High | Bearer token, loopback-only Host check — **SEC-03** |
| **Tampering** | Model output → shell | Critical | Command matcher + path grants — **SEC-01**, **SEC-06** |
| **Repudiation** | Audit log | Medium | Append-only JSONL, redacted, 0600 — **SEC-04** |
| **Information disclosure** | Audit log, sessions, token file | High | File modes 0600 + redaction — **SEC-04** |
| **Denial of service** | Server request body, autopilot loop | Medium | 2 MiB body cap, loop detection |
| **Elevation of privilege** | `sudo` via wrappers, `find -exec`, `xargs` | Critical | Wrapper unwrapping — **SEC-01** |
| **SSRF** | MCP `http` transport | High | URL validation, no redirects — **SEC-05** |

### Attack surface

- **External:** model endpoints (cloud providers), MCP HTTP servers, `ai-server` HTTP API
- **Internal:** shell command execution, plugin directory, MCP stdio servers, outbound scan targets (`ai pentest`), automatic free-provider discovery and outbound prompts (`ai free`), passive wireless scanning (`ai wifi`)
- **Data:** `~/.ai-cli/` (audit, permissions, checkpoints), `~/.cache/ai-cli/` (token, PID), `~/.local/share/ai-cli/` (sessions, MCP config)

---

## 3. Findings

### SEC-01 — Dangerous-command matcher bypassed by shell wrappers and encodings

**Severity: Critical** · CWE-184 (Incomplete List of Disallowed Input) · CWE-78 (OS Command Injection)

`dangerous_reason()` inspected only the first token of each segment. Anything that reached the payload indirectly was invisible:

| Input | Before | Impact |
|---|---|---|
| `bash -c 'rm -rf /'` | `None` | Full confirmation bypass |
| `sh -c 'mkfs.ext4 /dev/sda1'` | `None` | Filesystem destroyed, no prompt |
| `curl … \| base64 -d \| bash` | `None` | Encoded download-and-execute |
| `eval "$(curl …)"` | `None` | Remote code execution |
| `find / -exec rm -rf {} +` | `None` | Mass deletion |
| `echo / \| xargs rm -rf` | `None` | Mass deletion |
| `cp /dev/zero /dev/sda` | `None` | Block-device overwrite (`dd` was covered, `cp` was not) |
| `python3 -c 'os.system("rm -rf /")'` | `None` | Interpreter as a launcher |
| `r''m -rf /`, `\rm -rf /` | `None` | Quote/backslash splicing |
| `$'\x72\x6d' -rf /` | `None` | ANSI-C quoting |
| `(rm -rf /)`, `{ rm -rf /; }` | `None` | Grouping wrappers |
| `timeout 5 rm -rf /` | `None` | Wrapper with its own operand |
| `xargs -I{} rm -rf {}` | `None` | `xargs` flag consumed the command slot |
| `curl … \| env bash` | `None` | Wrapper between pipe and shell |

**Why Critical:** the user sees no prompt at all. `assume_yes` (`--yes`) makes it worse: the run proceeds unattended.

**Remediation.** Three layers now run before any match:
1. `_deobfuscate()` collapses quote splicing, backslash escapes, ANSI-C quoting and `( … )` / `{ …; }` grouping.
2. `_unwrap_code()` recovers the payload from `sh -c`/`eval`/`python -c`/`$()`/backticks — two levels deep.
3. `_dangerous_form()` matches each recovered form, with new rules for decoders between a download and a shell (`base64 -d`, `xxd -r`, `gunzip`), wrapper chains (`env`, `nohup`, `timeout N`), `find -exec`, `xargs` (flag-aware), `cp`/`install` to block devices, `file://` reads and metadata endpoints.

`segment_spec()` in `permissions.py` was extended in step with this: `timeout`, `nice`, `ionice` and `stdbuf` take an operand of their own, so the parser has to skip it to find the real command.

**Verification:** 27 flag-cases and 22 allow-cases in `test_security.py`. The allow-cases exist specifically to catch over-blocking — `timeout 30 apt update`, `nice -n 10 make -j4`, `xargs -I{} echo {}`, `(cd /tmp && ls)` and `rm -rf ./build` must all stay silent.

---

### SEC-02 — Path permission parser: quoted `;` split the command, hiding code

**Severity: Critical** · CWE-20 (Improper Input Validation)

`split_segments()` split on `;` without tracking quotes. This innocent-looking command was torn in two:

```
python3 -c "import shutil; shutil.copy('/etc/shadow','/tmp/safe/x')"
```

The second fragment no longer looked like an interpreter invocation, so the path scan never ran and `/etc/shadow` was read with a grant limited to `/tmp/safe`.

**Remediation.** `split_segments()` is now a quote-aware scanner: it tracks `'`/`"` state and backslash escapes, and only splits on operators outside quotes. Additionally, `_interpreter_paths()` treats every absolute path inside an interpreter one-liner as **both read and write** — deliberately coarse, because over-blocking is the safe direction for a security control.

**Verification:** `test_split_segments_respects_quotes`; the full bypass set in `test_path_grants_cannot_be_bypassed`.

---

### SEC-03 — Model server had no authentication and no Host validation

**Severity: High** · CWE-306 (Missing Authentication) · CWE-350 (Reliance on Reverse DNS / DNS rebinding)

`ai-server` bound to `127.0.0.1` and served `/generate`, `/shutdown` and `/cache/clear` to **any** local process, with no `Host` check. Two consequences:

1. Any unprivileged process on the machine could drive model inference or shut the server down.
2. A web page could reach it via **DNS rebinding** — the browser sends the request to `127.0.0.1` while the `Host` header names the attacker's domain.

**Remediation.**
- `server_auth.py` issues a 43-character token to `~/.cache/ai-cli/server.token` with mode **0600**, created before any bytes are written.
- Every request must carry `Authorization: Bearer <token>`, compared in constant time.
- The `Host` header must be a loopback name; anything else is `403`.
- `--no-auth` is refused unless the bind address is loopback, so an unauthenticated server can never be exposed on a network interface.
- Request bodies are capped at 2 MiB (`413`).

**Verification.** Live server test: no token → `401`, wrong token → `401`, valid token → reaches the model, `Host: evil.example.com` → `403`, 3 MiB body → `413`. All pinned in `test_security.py`.

---

### SEC-04 — Audit log stored secrets in a world-readable file

**Severity: High** · CWE-532 (Insertion of Sensitive Information into Log) · CWE-732 (Incorrect Permission Assignment)

`audit.record()` wrote the command verbatim to `~/.ai-cli/audit.jsonl` with the process umask (typically `0644`). Commands routinely carry credentials:

```
mysql -u root -p hunter2
export AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI…
curl -H "Authorization: Bearer eyJhbGci…"
```

The audit trail had *looser* permissions than the secrets it captured — and on a shared machine it was readable by every local user. `permissions.json` and session files had the same problem.

**Remediation.** A new `redaction.py` masks credential-shaped values: `name=value` pairs, `--flag value`, mysql's bare `-p`, bearer tokens, `scheme://user:pass@host`, `scheme://token@host`, and PEM private-key blocks. `audit.record()` redacts `detail` and every string in `meta`, and writes via an `O_APPEND` handle created `0600`. `permissions.py` and `session.py` now use `write_private()`.

**Verified no false positives:** `grep -p pattern`, `find /var -print`, `df -hT /var` and similar commands pass through byte-identical (7 pinned cases).

> Note: the module is named `redaction.py`, not `secrets.py`, to avoid shadowing Python's stdlib `secrets` module — which `server_auth` relies on.

---

### SEC-05 — MCP HTTP transport allowed SSRF to any destination

**Severity: High** · CWE-918 (Server-Side Request Forgery)

The MCP `http` transport passed `spec["url"]` straight to `urllib.request.urlopen`. Any scheme and any host were accepted:

| Target | Consequence |
|---|---|
| `file:///etc/passwd` | Local file read |
| `http://169.254.169.254/latest/meta-data/` | Cloud credentials (AWS/GCP/Azure) |
| `http://10.0.0.5:6379` | Internal service probing |
| `gopher://`, `dict://` | Protocol smuggling |

MCP server definitions are frequently copy-pasted from a README, so this is a realistic path from "install a plugin" to "exfiltrate the instance role".

**Remediation.** `validate_url()` permits only `http`/`https`, resolves the hostname and rejects metadata endpoints, private, link-local and reserved ranges unless `AI_MCP_ALLOW_PRIVATE=1` is set explicitly. Redirects are refused (`_NoRedirect`) — a `302` to `169.254.169.254` would otherwise defeat the check. Validation runs both when the server is **saved** and on **every call**, since the config file is hand-editable.

> Residual risk: DNS rebinding between validation and request is still theoretically possible. The real mitigation is running untrusted MCP servers in a network namespace; this control raises the bar substantially but is not a sandbox. Documented in the function docstring.

---

### SEC-06 — `curl`/`wget` with `file://` bypassed path grants

**Severity: Medium** · CWE-22 (Path Traversal)

`check_command()` classified `curl`/`wget` as network commands and never inspected their URL, so `curl file:///etc/shadow` read an ungranted file while appearing to be a download. Now treated as a dangerous command and scanned for `file://` paths.

---

### SEC-07 — Plugin execution not gated by the permission policy

**Severity: Medium** · CWE-693 (Protection Mechanism Failure)

`plugins.run_plugin()` executed files from `~/.ai-cli/tools/` without the permission check that `ai agent` and `ai auto` apply. Since the model can invoke `PLUGIN`, a plugin could reach paths the user never granted.

**Status:** Fixed. `plugins.run_plugin()` now runs every plugin through the OS sandbox (`sandbox.run_argv_sandboxed`, argv form — no shell round-trip), bind-mounts the plugin directory read-only inside bwrap, merges `permissions.list_permissions()` grants into the policy, and writes an audit record for every invocation. Plugins remain user-installed code, but they no longer execute with the agent's full ambient authority by default.

---

### SEC-08 — Autopilot had no verification of the completion claim

**Severity: Medium** · CWE-754 (Improper Check of Exceptional Conditions)

`ai auto` trusted `TASK_COMPLETE` without evidence, so a run could report success having done nothing. Fixed in the preceding change: completion requires a read-only check that exits 0, a premature claim is rejected, and loops/failure storms stop the run. *(Recorded here because it is a correctness-of-security-relevant-behaviour issue: the user acts on the report.)*

---

### Informational

| ID | Observation | Recommendation |
|---|---|---|
| I-01 | `run_command()` uses `shell=True` by design — it is the product's purpose. All guarding is heuristic. | Keep the OS user unprivileged; consider a container profile for `ai auto`. |
| I-02 | MCP `stdio` servers spawn arbitrary commands from config. | Same trust model as plugins; validate before first use. |
| I-03 | `recover.py` backups are stored unencrypted by default. | Optional — use `ai encrypt-backup` for sensitive paths; documented. |
| I-04 | `ai pentest` sends traffic to a third party by design. The scope file is the only authorisation; it is a file, not a signature. | Treat `~/.ai-cli/pentest-scope.json` as a privileged file (0600). Review it in code review when it changes. |
| I-05 | `ai free` sends the prompt to whichever free provider answers first. Provider choice is by latency, not by trust. | `ai free --list` shows the ranking before a prompt is sent. `AI_OFFLINE=1` forbids all probes. Never send secrets to a free provider; use `--provider local`. |
| I-06 | `ai wifi scan` observes broadcasts from networks near the machine, including networks that are not in scope. | Only networks named in the written scope are audited; out-of-scope networks are labelled `not in scope` and never analysed. Scan output is cached locally (0600-style scope) and can be deleted with the cache file. |

---

### 3.1 `ai pentest` — a target-authorised, not command-authorised, surface

Every other control in this document is a function of *what a command does*.
A scanner breaks that model: the same `curl` is benign or criminal depending on
whose host it reaches. So `pentest.py` adds a second axis — *what may be
touched* — and checks it before the first packet.

| Control | Implementation | Why it is not optional |
|---|---|---|
| Absent scope denies | `check_scope(host, None)` → `False` | Reading a missing file as "allow" would make the default state unrestricted. |
| Cloud metadata is never in scope | `NEVER_TOUCH` checked before the scope loop | `169.254.169.254` returns IAM credentials; a wrong scope entry must not be able to authorise it. |
| Over-wide scopes are inert | `_reasonable_scope()` — `/16` v4, `/48` v6, applied at `init` **and** at read | The file is plain JSON and can be hand-edited or written by an older version. A check only at write time is a check that can be skipped. |
| `authorised_by` required | `init_scope()` raises `ValueError` | It is the answer to "why was this host scanned". |
| No scan bypass | no `--yes`, no `--force` for `run`; `--force` only replaces the scope file | A bypass flag would make every other control advisory. |
| Scope file is `chmod 600` | `Scope.save()` | The file lists internal ranges and the authorising person. |
| Refusal precedes I/O | `run()` raises `ScopeError` before `probe_ports()` | Pinned by `test_run_refuses_out_of_scope_before_opening_a_socket`, which asserts no connect was attempted. |
| Range cap | `expand_targets()` refuses more than 256 hosts | A mistyped `/8` is 16 million addresses; the cap turns a typo into an error instead of an incident. |
| Per-host re-check | `_scan_host()` calls `check_scope()` again | An authorised range may contain addresses the user did not mean to touch. |
| No redirect following | `_fetch_raw()` returns 30x as data | A redirect into a private address is reported, not chased. |
| Evidence redaction | `pentest_report.redact()` before any renderer | Reports are attached to tickets and pasted into chat; they must not become a secret store. |

**Advanced probes (`--advanced`) stay read-only.** Two of them are *active but
harmless*: CORS sends `Origin: https://example.invalid`, and the open-redirect
probe sends a benign `?redirect=` sentinel. Neither contains an exploit payload
nor changes state; headers alone cannot prove how a server behaves. The skill
requires the model to describe these accurately — calling the whole pass
"passive" would mislead the person authorising the test.

Residual risk, stated plainly: the engine is non-destructive (GET and OPTIONS
only, no exploitation), but a port scan is still traffic. On a monitored
network it can trip an IDS, and against production it can consume connection
slots. `--concurrency` and `--delay` reduce this but cannot remove it. The skill
tells the model to ask about the maintenance window first; that is guidance,
not enforcement.

---

### 3.2 `ai free` — automatic provider selection is a privacy decision

Auto-discovery removes a usability problem but creates a data-flow question:
the tool, not the user, decides which third party receives a prompt.

| Control | Implementation | Why it matters |
|---|---|---|
| Discovery is inspectable | `ai free --list` prints rank, status, latency and model count before any prompt is sent | The user can see where a prompt would go. |
| Explicit offline mode | `AI_OFFLINE=1` replaces network probes with the cache plus local checks | Air-gapped machines must not hang on, or leak DNS for, a probe. |
| Bounded cache | 30-minute TTL in `~/.cache/ai-cli/free-ai-providers.json` | A stale "reachable" result must not keep routing prompts to a dead provider indefinitely. |
| No credentials stored | Providers are keyless by construction | There is no token to leak from a discovery cache. |
| Failure is reported | The answer names the provider and model that served it; failed attempts are in `ai usage` | A failover must not silently change who received the prompt. |

Residual risk, stated plainly: free providers may retain prompts to improve
their service. Ranking by latency optimises for availability, not for data
handling. The tool prints the chosen provider, but it cannot make the trust
decision for the user.

**`ai do --free` / `ai auto --free` extends that data flow to command output.**
The autopilot sends the goal *and the output of each executed command* back to
the model to decide the next step. On the free path that output leaves the host
too, so this is strictly opt-in: local remains the default, the launcher prints
a stderr notice before the first call, and `--local` overrides even
`AI_AUTO_FREE=1`. `AI_OFFLINE=1` still suppresses network probes. A hung local
model fails with a suggestion to use `--free`; it does **not** silently fail
over to a remote provider, because a timeout is not consent to disclose data.

---

### 3.3 `ai wifi` — a radio surface that must stay passive

A port scan sends packets to one authorised host. A WiFi tool can put frames
on the air that affect everyone nearby: a deauthentication frame disconnects
clients, and frame injection breaks the integrity of the network. So this
module is deliberately narrower than the tools it points at.

| Control | Implementation | Why it is not optional |
|---|---|---|
| Passive only | `passive_scan()` runs `iw dev <if> scan` as an argv list, never a shell string | No injected or spoofed frames; the AP's own broadcasts are the only input. |
| Scope before audit | `audit()` calls `check_scope()` on both SSID and BSSID first | A nearby network appearing in a scan is not the same as permission to assess it. |
| Exact scope entries | `check_scope()` uses exact names, or explicit `*.suffix` wildcards | A scope of `guest` must not silently authorise `corpguest`. |
| Active attacks absent | `active_refusal()` names deauth/injection/PMKID/key recovery as not implemented | A half-built attack is worse than no attack: it breaks things without the safeguards of the real tools. |
| Offline workflow | `scan --from FILE` and `load_scan()` | The audit can be reviewed without root or a second radio scan. |
| Manual hints are labelled | `hints()` says "ONLY on networks you own" and points at aircrack-ng | The user keeps responsibility for authorisation and the maintenance window. |

Residual risk, stated plainly: a passive scan is still observable — it can be
logged by a wireless IDS — and it reveals nearby SSIDs to the local cache.
Capabilities are read from what the AP broadcasts, so a finding describes
configuration, not a proven exploit. The report says exactly that.

---

## 4. Remediation summary

| ID | Severity | File(s) | Control added |
|---|---|---|---|
| SEC-01 | Critical | `autopilot.py` | Wrapper unwrapping, decoder detection, `find -exec`/`xargs`/`cp`-to-device rules |
| SEC-02 | Critical | `permissions.py` | Quote-aware segment split, interpreter path scan |
| SEC-03 | High | `server_auth.py`, `ai_server.py`, `ai_client.py` | Bearer token (0600), Host allow-list, 2 MiB body cap, loopback-only `--no-auth` |
| SEC-04 | High | `redaction.py`, `audit.py`, `permissions.py`, `session.py` | Secret masking, private file modes |
| SEC-05 | High | `mcp_client.py` | Scheme/address allow-list, no redirects, validate-on-save |
| SEC-06 | Medium | `autopilot.py`, `permissions.py` | `file://` treated as local read |
| SEC-07 | Medium | `plugins.py` | Documented limitation + recommendation |
| SEC-08 | Medium | `autopilot.py` | Completion requires a passing check |

---

## 5. Verification

```
$ python3 -m pytest tests/
511 passed

$ python3 -m pyflakes *.py tests/*.py
(no output)

$ bash -n ai && bash -n install.sh
(no output)
```

Security-specific coverage — `tests/test_security.py`, 164 tests:

| Group | Tests | What is pinned |
|---|---|---|
| SEC-01 matcher | 49 | 27 must-flag (wrappers, encodings, obfuscation, interpreters), 22 must-allow |
| SEC-02 permissions | 16 | 9 bypass attempts blocked, 5 legitimate commands allowed, quote-splitting, opt-in behaviour |
| SEC-03 server auth | 16 | token creation/mode/precedence, Host parsing, bearer parsing, live 401/403/503, `--no-auth` refusal |
| SEC-04 redaction | 21 | 10 secret shapes masked, 7 commands byte-identical, audit + permissions file modes, private write |
| SEC-05 SSRF | 13 | 9 blocked targets, 3 loopback allowed, private opt-in, validate-before-save |
| **Total** | **164** | |

Wheel build verified in a clean venv: `redaction`, `server_auth`, `audit` and `mcp_client` all import and behave correctly.

---

## 6. Recommended next steps

 **Now**
1. ~~Route `plugins.run_plugin()` through `ai_helper.py guard` so plugin calls are permission-checked and audited (SEC-07).~~ **Done:** plugins run through `sandbox.run_argv_sandboxed` with audit records (see SEC-07).
2. ~~Add a `--sandbox` mode for `ai auto` that runs commands under `bwrap`/`systemd-run` when available — heuristic guarding has a ceiling; namespaces do not.~~ **Done:** `sandbox.py` + `--sandbox` / `AI_SANDBOX` (bwrap → systemd-run → rlimit), wired into `autopilot.run_command`, the verify check, the coding agent's `bash`/`bg` tools and `plugins.run_plugin()`; covered by `tests/test_sandbox.py`. **Sandboxing is now on by default** for model commands (`AI_SANDBOX=off` / `--no-sandbox` opts out); trusted lifecycle hooks pass an explicit off policy. Permission grants are merged into the sandbox policy at prepare time, and a dedicated `security` CI job gates `test_security.py` + `test_sandbox.py`.

**Next sprint**
3. Publish a threat-model doc for the skill system (`LOAD_SKILL`) — skills can influence the prompt, so they are a prompt-injection surface.
4. Add Semgrep rules for `shell=True` sinks and a CI job that runs `tests/test_security.py` as a gate.
5. Consider signed skill bundles, so `ai skills install` from a URL cannot deliver arbitrary prompts.

**Standing**
6. Treat every model output as attacker-controlled: new matcher rules should come with a test in both the *must-flag* and *must-allow* tables.
