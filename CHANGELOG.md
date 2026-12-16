# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### OS-level sandbox for model commands

- New `sandbox.py`: model-proposed shell commands can now run inside a real
  OS sandbox instead of relying only on the static permission gate.
  Backends, strongest first: **bubblewrap** (private namespaces, read-only
  system dirs, writable cwd/grants only, network off by default),
  **systemd-run** (`DynamicUser`, `ProtectSystem=strict`, resource caps),
  and an **rlimit fallback** (CPU/memory/file/process caps + scrubbed
  environment). Selection is by live probe, never by binary presence.
- **On by default** for model commands: with `AI_SANDBOX` unset the policy
  is `auto` (strongest working backend, degrading to rlimit);
  `AI_SANDBOX=off` / `--no-sandbox` opts out. User-authored lifecycle hooks
  pass an explicit off policy and stay trusted/unsandboxed.
- Wired into `autopilot.run_command` (autopilot loop, verify check,
  coding-agent `bash`/`bg` tools) and covered by `tests/test_sandbox.py`.
- `plugins.run_plugin()` now runs through the sandbox too (argv form, no
  shell round-trip; plugin dir bind-mounted read-only; audit record per
  invocation) — closes SEC-07.
- Permission grants from `permissions.list_permissions()` are merged into
  every sandbox policy at prepare time, so bwrap/systemd binds mirror
  exactly what the static gate allows. Default resource caps raised
  (2 GB RAM / 256 processes / 512 MB files) so real builds (`node`,
  `make -j`) survive the rlimit fallback.
- Dedicated `security` CI job gates `tests/test_security.py` +
  `tests/test_sandbox.py` on Python 3.11/3.12 (lite env, no extras).

### macOS fixes from the one-off CI run

- Permissions paths are now canonicalised with `Path.resolve()` on
  both sides (`permissions._paths` for grants, `_expand_path` for
  command tokens): on systems with symlinked prefixes (macOS
  `/tmp` → `/private/tmp`, `/etc` → `/private/etc`) grants previously
  never matched checks, and symlink smuggling past the gate is closed
  as a side effect.
- The coding agent's `resolve_path` compares against the resolved
  `state.cwd`, so projects under symlinked directories (e.g. macOS
  tmp dirs) are no longer misclassified as outside-project.
- CI: the opt-in macOS leg moved from `macos-14` (retired; jobs were
  cancelled) to `macos-latest`.
- Tests made platform-aware where they assumed Linux (`/etc/hostname`,
  resolved `/tmp` expectations, package-manager probe output).

## [6.2.0] - 2026-12-09

### Chat with AI on the project page

- The GitHub Pages site now has a built-in Persian chat widget
  (`docs/index.html`): talk to a live model right from the page, no
  install and no API key. Default mode uses the free Pollinations API
  (CORS-open, anonymous quota) and falls back to your own local
  `ai node` when needed; you can also bring your own key/endpoint
  (OpenAI-compatible presets: OpenRouter, Groq, GitHub Models, local
  Ollama) — settings, including any key, stay in the browser's
  `localStorage` only. Responses stream when the backend sends SSE.
- `distributed_ai.web_ui` gained CORS + Private-Network-Access
  preflight handling (and `OPTIONS` routes) so browser pages on other
  origins — the Pages chat included — can call a local node; covered
  by a new preflight test in `tests/test_distributed_webui.py`.
- Chat polish: conversation history persists in `localStorage` across
  reloads (with a «پاک‌کردن گفتگو» button to erase it), each reply shows
  the model that produced it, bot answers render a minimal XSS-safe
  Markdown subset (code blocks/spans, bold, italic, https links —
  everything is escaped first), and an optional dedicated Pollinations
  API key can be stored in settings (sent as a Bearer header) or
  bootstrapped from a `#k=…` fragment link for trusted sharing.

### Chat-only page; bash cwd; mypy strict complete

- The project page is now only the chat environment: hero, cards and
  footer were removed and the chat panel fills the viewport (no
  open/close plumbing). Bot answers now also render lists and tables
  in the same XSS-safe Markdown subset (verified against script and
  `javascript:` injection in jsdom end-to-end tests).
- Added a 1280x630 `docs/og.png` social-preview image and og:/twitter:
  meta tags so shared links render a proper preview card.
- `ai code`'s bash tool now runs in the project directory
  (`state.cwd`): `autopilot.run_command` gained a `cwd` parameter and
  `tool_bash` passes it, instead of inheriting the host process cwd.
  Regression test: `test_bash_tool_runs_in_state_cwd`.
- mypy strict debt closed: all 517 strict findings across the 51 root
  modules are fixed (annotation-only, plus integration fixes for
  redundant casts and cross-module signatures), and
  `[tool.mypy] strict = true` now enforces zero errors in CI.

## [6.1.0] - 2026-12-09

### GitHub launch: green CI, complete Pages site, first release

- CI on `main` had been red for a full day, failing at the pyflakes step in
  two test files; behind that sat 93 default-mode mypy errors (the
  `--strict` invocation in CI had never passed and was merely reported as
  skipped). All pyflakes and default-mode mypy findings are fixed, the
  linters are pinned in CI, and the enforced mypy baseline now lives in
  `pyproject.toml` (`[tool.mypy]`) at zero errors — strict mode (~500 legacy
  findings, mostly unannotated functions) remains tracked future work.
- CI test jobs now install `aiohttp` and `pytest-asyncio`, without which the
  distributed web-UI tests could not even be collected; the test module also
  skips cleanly in lite environments via `pytest.importorskip`.
- The GitHub Pages site (`docs/index.html`) is now a complete project page:
  live CI/Pages badges, one-line `curl` install, coding-agent and free-cloud
  sections, command/security/skills overviews, and links to every doc.
  README gained a Pages-live badge.
- Added GitHub issue templates (bug report / feature request) wired to the
  README, the Pages site and `SECURITY.md`.
- Type-only fixes with one robustness gain: `permissions._paths` normalises
  a corrupt permissions file to empty lists instead of crashing on
  `in`/append against a bool, and `check_command` gained a `CommandPolicy`
  TypedDict so callers see `violations` as a list.

### `ai code`: a Claude Code-style coding agent

- Bare `ai` (in a terminal) and `./run` now open a coding REPL instead of a
  numbered menu. `ai code "task"` runs one task and exits; piped stdin still
  gives the explicit "no prompt" error so scripts cannot hang on a REPL.
- The agent reads files, lists directories, runs gated bash commands, and
  writes/edits files through small fenced tool calls. Every tool result is fed
  back to the model, so it can inspect and correct its own work.
- Safety reuses the existing gates: dangerous commands need confirmation
  (`/yes` opts in), file edits are backed up with `recover.protect` before
  writing, and paths outside the project require `ai grant <path> [kind]`.
- Slash commands: `/help`, `/model`, `/provider`, `/cwd`, `/yes`, `/grant`,
  `/diff` (git diff review), `/compact`, `/skills`, `/memory`, `/short`, `/clear`,
  `/resume`, `/exit`. Skills and memories are injected into the model context.
  History is saved to a session on exit.
- Added a `grep` tool: regex search across the project, skipping caches, venvs
  and large files, with the same path/permission gate as every other tool.
- `--short` swaps in a much smaller system prompt (read/write/bash only) for
  weaker free models; `/short` toggles it inside the REPL.
- `--json` / `--ndjson` for `ai code`: tool, final and error events as one
  JSON document or a stream of JSON lines, with human output suppressed.
- Fixed an off-by-one in the launcher that prevented `ai code --resume` from
  ever reaching the agent.
- AlphaCode loop, continued: each turn now gathers project/session/memory/skill
  context automatically (so `--resume` really restores continuity), and the
  session is persisted after every turn instead of only on exit.
- Added `/plan` (short model-produced plan injected into context), a `todo`
  tool with `/todo` display, and `/poke` to continue the last task.
- Added `/swarm`, `/doctor`, `/models` and `/sessions` slash commands that run
  the existing ai commands through the same safety gate.
- Added a `webfetch` tool with an SSRF guard: public http(s) only, no embedded
  credentials, private/loopback IPs blocked on the initial request and on
  every redirect.
- `ai repl` is now an alias of `ai code`; `ai code --resume` (no name) resumes
  the newest saved session.
- Added four more AlphaCode-style tools: `mcp` (calls configured MCP servers
  through `ai mcp call`), `session_search` (finds past sessions), `batch`
  (several gated commands in order) and `multiedit` (several backed-up edits).
- Added `/mcp`, `/session-search`, and `/plugins` slash commands alongside the
  existing `/sessions` and `/doctor` shortcuts.
- Added a keyless `websearch` tool and `/websearch` command: DuckDuckGo HTML
  results with an Instant Answer fallback, routed through the same SSRF guard
  as `webfetch`.
- Added `code_agent` to `py-modules` so wheel installs ship the coding agent
  too (the installer already copied `*.py`).
- Added AlphaCode-style UX: coloured `● Tool(...)` lines with `/theme`,
  `/tools [filter]` (tool discovery), `/initiative` (next-step suggestions),
  and `bg` / `jobs` for background commands with gated execution.
- Context is now budget-capped (12000 chars, 4000 in `--short`) so long
  sessions and skill catalogues cannot crowd out the task itself.
- Inspired by AlphaCode: the agent now runs relevant tests after edits and
  ends with a Changed / Verified / Remaining report; `ai run "task"` and
  `ai code --resume [name]` mirror its one-shot and resume workflow.
- No torch import — the lite installer and free cloud models work as-is.

### AlphaCode parity: hooks, scheduling, self-review and auto-poke

- Lifecycle hooks (`hooks.py`): `turn_start` / `pre_tool` / `post_tool` /
  `turn_end` commands from a `hooks` block in `~/.ai-cli.json`, with
  `pre_tool_timeout_ms`. Hooks pass the permission gate and audit log and
  inherit the terminal environment; `pre_tool` blocks on non-zero exit and
  fails open on timeout. `/hooks` lists them and a `hook` event is emitted in
  JSON/NDJSON mode.
- Scheduled tasks (`schedule.py` + `ai schedule`): one-shot and recurring jobs
  with `--in-minutes`, `--every-minutes`, `--at` (RFC 3339) and `--prompt-file`.
  `list`, `pause`, `resume`, `cancel`, `due` and `run-due` manage jobs; each
  due job runs in a fresh named session. An occurrence is recorded before it
  runs so a crash cannot repeat side effects, and one overdue run catches up
  after downtime. The in-chat `schedule` tool and `/schedule` command expose
  create/list/cancel to the model.
- Self-review: `/review` reads `git diff`, asks the model to critique it and
  loads the verdict into context before the final report.
- Auto-poke: when a report's `Remaining:` line names unfinished work, the
  agent follows up on itself up to two times. Opt-in via `/autopoke` or
  `features.auto_poke` in the config.
- `autopilot.run_command` gained an optional `env` argument so hooks can
  inherit the terminal environment without a new shell-execution site.
- 36 new tests (857 total); all review gates pass.

### AlphaCode parity: apply_patch, evidence ledger and failure guard

- `apply_patch` tool (`patcher.py`): applies a `*** Begin Patch` block with
  `Update File` / `Add File` / `Delete File` operations in one step. A single
  file may carry several `@@` hunks, each matched independently like a real
  unified diff, and CRLF files keep their line endings. Every file is backed up
  through `recover.protect` before it is written, adding over an existing file
  and deleting or updating a missing one are refused, and all paths go through
  `resolve_path` (so `../` escapes still need `ai grant`). Blank padding around
  the block is tolerated. Unlike `edit`/`multiedit` it can create and remove
  files, not just swap text.
- Verification evidence ledger (`evidence.py`): every check command the agent
  runs (`pytest`, `pyflakes`, `ruff`, `cargo test`, `bash -n`,
  `review_gate.py`, …) is recorded against a fingerprint of the working tree.
  Any later `write` / `edit` / `multiedit` / `apply_patch` marks that evidence
  **stale**, so a `Verified:` claim can never cite a run that predates the last
  edit. The block is injected into the model prompt and `/evidence` prints it.
- Repeated-failure guard: the same failing command three times in a row stops
  the loop with a "change approach" note instead of burning the remaining
  iterations. One success clears the streak.
- Success is now read from the shell exit marker (`[exit N]`) instead of a
  prefix guess, so a failing `pytest` is recorded as failed evidence and counts
  towards the guard rather than passing as a healthy run.
- 54 new tests (911 total); all review gates and `pyflakes` pass.

### Install: 39 MB archive and an unconditional 230 MB model download

- The piped installer fetched the whole repository — including the 35 MB Rust
  `llmfit/` sub-project and the test/docs trees — although it only installs
  `*.py`, `skills/` and `ai`. `.gitattributes` now marks those paths
  `export-ignore`, so the GitHub tarball is about 1 MB instead of 39 MB.
- The tarball download had no explicit time ceiling and restarted from zero on
  every failure. It now uses an explicit 600s ceiling, resumes a partial file,
  and falls back to `codeload.github.com` before giving up. A `max-time = 8`
  in `~/.curlrc` or a proxy wrapper can no longer truncate it at 8 seconds.
- torch and transformers were downloaded even though they are only needed for
  **local** models. `AI_CLI_LITE=1` (and the automatic choice when an index is
  unreachable) installs a working CLI in seconds and prints the exact commands
  to add local models later.
- pip retries are bounded (2 attempts, 300s each, 5 internal retries, 30s per
  retry instead of 10/120), a PyPI mirror can be set with
  `AI_CLI_PIP_INDEX_URL`, and the preflight probes that mirror instead of a
  hard-coded pypi.org.

### Authenticated scans, range summaries, and cheaper DNS

- `ai pentest run --auth-file FILE` sends `Name: value` headers (a session
  cookie, a bearer token) with every probe. The file must be `0600` or the
  installer warns; malformed lines are refused rather than silently dropped.
  A 401/403 or a redirect to a login page produces a finding that says the
  report describes the anonymous view. Credentials never enter a report or an
  evidence string; reports record `authenticated` and the source path.
- `ai pentest scan` now prints one aggregate table (hosts, findings, severity
  breakdown, worst host) and writes `<name>-summary.json` beside per-host
  reports. `--format json` over a range emits **one** JSON document with a
  `summary` and a `reports` array instead of concatenated documents that no
  parser accepts.
- `Finding.port` carries the port number, so open ports no longer come from
  splitting a target string on `:` — which breaks on IPv6.
- DNS answers are memoised per process for 300s: a range of subdomains under
  one registrable domain asks SPF and DMARC once, not once per host. Missing
  records are cached too. `dns_cache_stats()`/`clear_dns_cache()` expose it.
- `free_ai.auto_generate()` keeps its known-good default model while the
  provider still lists it, and follows the live catalog when a model is retired.
- `scripts/bench_pentest.py` gained `--simulate-latency` and `--min-speedup`; a
  new CI job uses them to fail the build if the port scan stops overlapping
  connects. The speedup is now measured against a fixed delay rather than a
  loopback that refuses instantly.

### Targets with a port, honest DNS, and CI-friendly exit codes

- **`ai pentest run host:8080` used to be refused.** The port stayed glued to
  the host, so the scope gate saw `10.0.0.5:8080` — a socket, not a host — and
  rejected a target the user was authorised to scan. `parse_target()` now keeps
  host, scheme and port apart: the gate matches on the host, the scan adds the
  named port to its list, and `https://host:8080` speaks TLS on 8080 instead of
  being silently probed as plain HTTP. Bracketed IPv6 (`[::1]:8443`) works too.
- **A scan of a range no longer overwrites its own report.** `--output r.json`
  over a /24 wrote the same file 254 times and kept the last host. Each host now
  gets `r-01-10.0.0.5.json`, so the run that takes longest to produce cannot
  lose its results.
- **`--fail-on none|info|low|medium|high|critical`** (default `high`) decides
  the exit code, so a CI job can gate on findings instead of parsing stdout.
  The default keeps the previous behaviour: only high/critical fail.
- **DMARC was reported from the wrong field.** The regex matched `p=reject`
  and the severity came from "is there any record", so a domain with the
  strongest policy still got a medium "policy is none" finding. The policy
  value is read now; `sp=none` and multiple SPF records are reported as the
  separate problems they are.
- **A missing `dig` invented findings.** `_dig()` returned `""` both for "no
  record" and "dig is not installed", so every domain on a machine without
  dnsutils was reported as having no SPF and no DMARC. It now returns `None`
  for "could not look" and the probe emits one info line saying the DNS checks
  were skipped.
- **`probe_paths` and `probe_backups` probe in parallel.** 26 sensitive paths
  and 32 backup paths, each with a 3-4s timeout, took over a minute against a
  host that blackholes unknown paths. A bounded pool of 8 finishes in seconds
  and keeps catalogue order, so reports stay comparable.
- **`__Host-`/`__Secure-` cookie contracts are checked.** A prefixed cookie
  without `Secure`/`Path=/`/without `Domain=` is silently dropped by every
  browser — "login just does not work", from the outside. HSTS without
  `includeSubDomains` is now a low finding instead of a clean pass.
- **CSP `*.example.com` is not a wildcard.** Only a bare `*` source allows any
  origin; the subdomain form was flagged as an open policy.
- **`openssl s_client -tlsv1_1` does not exist.** The verify line for an
  obsolete TLS version used the protocol name as a flag, so the command a user
  was told to run failed — and a failed verify reads as a false positive.
- **SARIF rule names are redacted.** `shortDescription` was redacted but the
  rule `name` and the rule id (derived from the title) were not, so a banner
  echoing a token could reach both.
- **`ai doctor` agrees with the installer** on the Python floor (3.11+, not
  3.10) and reports RAM through `sysconf` when `/proc` is absent, instead of
  printing "? GB" on macOS and the BSDs.
- **`ai wifi` keeps the SSID as typed.** The scope is an authorisation record;
  `--ssid HomeNet` was stored as `homenet`. Matching stays case-insensitive so
  existing scope files keep working. 5/6 GHz scans now report their channel
  (it lives in `primary channel`, not the DS parameter set), an unknown signal
  prints `?` instead of `0 dBm`, `ai wifi hints` uses the configured interface,
  and a malformed `ESSID:` line no longer raises `IndexError`.
- **`audit.record()` keeps its "never raises" promise** for an unserialisable
  `meta` value: `json.dumps` raised `TypeError`, which was not caught.

### Fixture-driven honesty: pentest probes, interface choice, smaller index

- **`ai wifi scan` refuses to guess between two radios.** A host with `wlan0`
  and a monitor-mode `wlan1` (or two NICs) used to scan whichever `iw dev`
  listed first. It now lists the interfaces and asks for `--iface`, because the
  wrong radio produces a report about networks nobody meant to assess.
- **The help index only shells out for installed commands.** `ai kb build`
  checked the PATH first, so 92 missing binaries no longer cost a shell start
  each; a build dropped from 0.37s to 0.24s here. Missing commands keep their
  catalogue entry and are marked `installed: false`; `kb build`, `kb show` and
  `ai doctor` all print `Installed here: N of 232` so an empty `help` field is
  not mistaken for a bug.
- **A CSP with `strict-dynamic` no longer hides its other weaknesses.** The
  guard filtered *every* problem away when `unsafe-inline` was absent, so
  `'unsafe-eval'` or a wildcard source produced no finding at all. Only the
  `unsafe-inline` note is suppressed now, which is what browsers do.
- **`ACAO: *` with `Allow-Credentials: true` is a misconfiguration, not a
  hole.** Browsers reject that combination, so it is reported as low
  ("rejected by browsers") instead of high "trusts arbitrary origins". A
  reflected origin or `null` with credentials stays high.
- Eight captured responses (`tests/fixtures/http_captures.json`: stock nginx,
  Express, Django admin, a nonce+strict-dynamic SPA, a wildcard policy, short
  HSTS, wildcard CORS, an Apache directory listing) now drive the header, CSP,
  cookie and disclosure probes. The two bugs above were found by that fixture.

### `ai wifi diff` — verify that a fix actually landed

- **New `ai wifi diff <before> [after]`** compares two scans (JSON cache or raw
  `iw`/`iwlist` text) keyed by BSSID and labels every change *improved*,
  *worsened*, *new* or *gone* using encryption strength, 802.11w state and WPS.
  A field dump alone leaves the user to work out whether "PMF capable →
  required" is a win; the verdict does that arithmetic. `--json` for tooling.
  With one file, the cached last scan is the "after" side.
- Scope-file errors now say `pass --force` instead of the Python keyword
  `force=True`, in both `ai wifi` and `ai pentest`.

### WiFi parsing: two false findings found by a real `iw` capture

- **An open access point is no longer reported as WEP.** The parser searched
  the whole scan for the word "Privacy", so one encrypted AP in range turned
  every open network into "WEP" — and hid the critical "no encryption" finding.
  The flag is now tracked per BSS from its own `capability:` line.
- **PMF is detected in real `iw` output.** 802.11w state appears as
  `MFP-capable` / `MFP-required` inside the RSN capabilities line; the parser
  only understood a "Management Frame Protection … supported" sentence, so every
  real WPA2 network was flagged as unprotected. `pmf_required` now separates
  "required" from "capable", and a WPA2 AP that advertises only capable gets a
  low finding: clients can still skip PMF, so the protection is downgradeable.
- `ai wifi scan`/`audit` render `PMF: required | capable (optional) | not
  advertised` instead of a bare boolean.
- A realistic six-AP capture (`tests/fixtures/iw_scan.txt`: WPA2, open, WPA3-SAE,
  hidden SSID, WPA+TKIP+WPS, WEP) now drives the parser and audit tests.

### Knowledge is built at install time and visible in `ai doctor`

- **The installer builds the offline help index once.** `ai kb show` used to be
  empty until the user found and ran `ai kb build`; `install.sh` now writes
  `$PREFIX/lib/ai/help_index.json` and exports `AI_KB_PATH` from `env.sh`, so
  the first run is already warm. A failure is a note, never a failed install.
- **Index building runs in a thread pool.** 232 sequential `<cmd> --help`
  subprocesses made an install-time build look hung; eight workers cut it to a
  fraction while keeping the file in catalogue order.
- **`ai doctor` reports the knowledge layer** — indexed commands, index path,
  available skills and expert-guide count. An empty index now reads
  `no help index — run ai kb build` instead of being invisible.
- **`ai explain` obeys the configured provider, model and `AI_OFFLINE`.**
  It used to call a hardcoded free cloud model first (a network request even
  with `AI_OFFLINE=1`) and fall back to a hardcoded local model, ignoring
  `ai config set model`.
- **`ai tools <unknown>` says so** instead of printing `(0)` and stopping.
- `ai --help` no longer advertises a stale catalogue size (was "110+"/"230+",
  the catalogue has 232); a test now compares the help text with the real count.
- **`doctor.format_report` no longer raises `KeyError`** on partial reports,
  such as `--json` dumps from older versions.

### Offline mode now covers local model loading

- `AI_OFFLINE=1` passes `local_files_only=True` to every `from_pretrained`
  call, so a model that is not already cached fails immediately with an
  actionable message instead of hanging on the HF Hub. Cached models still load
  and work normally offline.

### Runtime audit: dangerous-tool guides and a usable help index

- **`ai tool` now has expert guides for `rm`, `mkfs`, `cryptsetup` and `nft`** —
  the four high-risk tools that were only present in the catalogue. Each guide
  has four concrete gotchas, a safety rule and a safe example, and is injected
  into `ai linux` context when the task mentions it.
- **`ai kb show` explains an empty index** instead of printing a bare `0`, and
  `AI_KB_PATH` lets the index live outside the default home path.
- **A source checkout no longer runs an older installed copy.** The launcher
  sourced `env.sh` before looking for its own `ai_engine.py`, so a previous
  `/usr/local/lib/ai` install silently shadowed the checkout. The checkout now
  wins; the installed launcher (which has no engine beside it) is unchanged.

### Installer: recover a venv without pip

- **`install.sh` no longer loops four times on `No module named pip`.** A venv
  can be created successfully yet lack pip when `ensurepip` is packaged
  separately (Debian/Ubuntu) or a previous install left a partial venv. The
  installer now checks once and restores pip via `ensurepip`, then PyPA's
  `get-pip.py`, then a host pip targeting the venv. If none works it fails
  immediately with the exact `python3-venv` fix instead of retrying the same
  broken command. A mid-install disappearance of pip is also detected.
- **Dependency indexes are probed once before the retry loop.** If neither the
  CPU-only torch index nor PyPI answers, the installer fails immediately with a
  proxy/network hint instead of spending four long pip timeouts. A single
  failed URL is only a warning, and `AI_CLI_SKIP_PREFLIGHT=1` disables the check
  for proxied or air-gapped setups. A new smoke test creates a real
  `--without-pip` venv so the ensurepip repair is exercised without downloads.

### Autopilot generation: opt-in free providers and a local hang guard

- **`ai do --free` and `ai auto --free`** now run the plan → execute → verify
  loop on `free_ai.auto_generate` instead of the local model, with the same
  automatic provider failover as `ai free`. No local server is started on that
  path. `--local` forces the old behaviour, and `AI_AUTO_FREE=1` makes the free
  path the default for users who explicitly opt in. Free remains opt-in because
  every goal and command output is sent to the answering provider — see
  `SECURITY.md`.
- **`free_ai.generate_for_agent()`** adapts the discovery report to the
  `generate(prompt, system=...)` shape the autopilot and agents expect. Total
  failure now raises an error naming every tried provider and its reason, so a
  failed step is diagnosable instead of silently empty.
- **A hung local model no longer hangs the run.** `ai_engine.batch_generate_with_timeout()`
  answers (or fails) within `AUTO_TIMEOUT` — 120 seconds by default — using a
  daemon worker so the CLI can still exit. The error suggests `--free`.

### Linux expertise, real execution, and authorised WiFi assessment

- **Catalogue expanded from 110 to 232 commands.** `linux_kb_extra.py` adds
  tools across disks, networking, SELinux, LVM, containers, wireless and
  security, merged into the single existing `linux_kb` API with no duplicates.
- **`linux_guides.py`** adds 32 expert guides (use case, gotchas, safety,
  related tools, a safe example) and 7 task playbooks for the jobs people
  actually ask about: disk full, service down, port in use, permission denied,
  slow host, network unreachable, wifi problems. `ai linux` now injects the
  relevant guidance into the agent context, so the model is told what bites
  people about a tool, not only that the tool exists.
- **`ai tools [query]` and `ai tool <name>`** make that knowledge reachable
  without guessing: a catalogue browser and a per-tool expert guide.
- **`ai do "task"`** is an explicit alias for `ai auto`, the "go and actually
  do the work" path: plan → execute → verify. Dangerous steps still require
  `--yes`, every command passes the shared permission gate, and success is
  only reported after the verification step passes.

- **`ai wifi` — passive, scope-gated WiFi configuration assessment.** A WiFi
  tool is different from a port scanner: a deauth frame disconnects real
  people. This module therefore implements only passive scanning
  (`iw dev <if> scan`), parsing of what the AP already broadcasts, auditing
  the *configuration* of an in-scope network (open/WEP/WPA/WPA2/WPA3, WPS,
  802.11w/PMF, hidden SSID), and hints for deeper manual checks.
  - **No deauth, no injection, no PMKID extraction, no key recovery.** These
    are explicitly refused by `ai wifi active` with the reason and the
    authorisation boundary, rather than being implemented badly.
  - **Written scope before any audit.** Missing scope denies, entries match
    exactly (a scope of `guest` does not authorise `corpguest`), wildcards are
    supported, the file is `chmod 600`, and out-of-scope networks are refused.
  - **Passive scan parses in-process and caches results**, so `audit` and
    `hints` work offline against the last scan or a saved `iw` output file.
  - `scan --from FILE` accepts saved output, which makes the whole workflow
    testable without root or a radio.

### Tests

- 40 new tests: 13 for the expanded catalogue and guidance, 19 for WiFi scope
  and audit semantics (including that scan uses an argv list with no shell and
  that active attacks are refused), and 9 new launcher-level CLI tests.


### Free AI: automatic discovery and use

- **`ai free`** discovers every registered keyless provider at runtime instead
  of requiring the user to know which one is up. It reads each provider's live
  model catalogue, measures reachability and latency, caches the result for 30
  minutes, ranks the survivors, and uses the best one. A provider that refuses
  a generation fails over to the next; the answer reports which provider *and
  model* actually served it.
- **The default failover path now uses discovery.** Previously a local model
  failure only tried OpenCode, so a machine without the OpenCode CLI had no
  fallback at all even though BlockRun is a keyless HTTP endpoint. `ai route`
  likewise prepends the locally discovered providers to its retry order (the
  local model stays first — offline, private and free).
- **`AI_OFFLINE=1` skips all network probes** and falls back to the cache plus
  local CLI checks. `ai free --list --refresh` forces a fresh probe.
- **`ai models` remains the simple catalogue**; `ai free --list` is the health
  and latency view. Usage counters are shared with `ai usage`.

### Pentest refinements

- **Scope `exclude` entries.** `ai pentest init --exclude <host>` removes a host
  or range from an otherwise authorised CIDR — needed when part of a network is
  production. Exclusions are checked before inclusions and survive save/load.
  An excluded member of a CIDR/range is skipped; naming that host directly is
  still refused, so an exclusion cannot be mistaken for "nothing happened".
- **Short-TTL DNS cache (5 minutes) in `check_scope`.** Hostname scope entries
  and hostname targets no longer trigger a `getaddrinfo` per comparison, which
  made large ranges slow and results resolver-dependent.
- **`ai pentest hints` infers the scheme** from the open ports (or an explicit
  URL) instead of always printing `https://` nuclei/nikto commands for a
  HTTP-only host. TLS commands are only shown when a TLS port is open.
- **`scripts/bench_pentest.py`** measures the real concurrency speedup against
  a scoped host. A CI test measures the same property with simulated connect
  latency, so the "parallel is faster" claim is now a measurement, not an
  assertion.

### Build/CI

- **Python matrix aligned with `requires-python`.** `pyproject.toml` declares
  `>=3.11` and `tests/test_packaging.py` imports `tomllib` unconditionally, but
  CI still ran 3.10 jobs that could not even collect the tests. The 3.10 entries
  are removed from both matrices and a regression test pins the consistency.

### Tests

- 29 new tests: 14 for free-provider discovery/failover/router integration, 7
  launcher-level CLI tests (including the pentest subcommands, which were
  previously only tested at Python level), 7 for DNS caching, exclusions and
  measured concurrency, and 1 packaging/CI consistency test.
- The CLI test harness now forces `AI_ENV_FILE` to an empty file so `bash ai`
  resolves modules from the checkout instead of a stale installed copy.


### Added
- **`ai pentest` — a scope-gated, non-destructive penetration test.** Every
  other module in this repo is guarded by *what a command does*. A scanner
  cannot be: `curl` is harmless against your own staging box and a crime
  against someone else's, so a pentest also has to be guarded by *what it
  touches*. The scope check runs first, on every request, before a socket is
  opened:

  - **No scope file means nothing is scanned.** Absence is read as *unknown*,
    not *allow*.
  - **`169.254.169.254` and `metadata.google.internal` are refused even when
    the scope file authorises them.** The one host that hands over cloud
    credentials is checked before the scope is consulted, so a tired scope
    entry cannot expose it.
  - **A scope wider than `/16` (`/48` for IPv6) is rejected.** A hand-written
    `0.0.0.0/0` would otherwise authorise the entire internet — the exact
    mistake a scope guard exists to prevent. It is rejected at `init` *and*
    ignored at read time, because the file is plain JSON.
  - **`authorised_by` is mandatory.** It is the record produced when someone
    asks why that host was scanned.
  - **`--force` replaces the scope file; it never bypasses a scan.** There is
    no `--yes` and no flag that widens authorisation.
  - **The scope file is `chmod 600`** and is not silently overwritten.

  What it checks in a first pass: TCP port exposure (with database, Docker
  API, Redis and admin ports ranked as findings in themselves), the sensitive
  path list (`.git/config`, `.env`, `backup.sql`, `actuator/env`,
  `phpinfo.php`, `.ssh/id_rsa`), missing security headers on HTML, redirects
  into the metadata endpoint or private ranges (SSRF), obsolete TLS versions,
  certificate expiry and verification, and server banner disclosure.

  Two details worth naming because they decide whether the output is usable:
  - **Soft-404s are not findings.** A catch-all route that returns 200 with the
    index page makes every path look exposed, so each sensitive path is
    validated against the artefact's shape — `.env` must contain `KEY=VALUE`,
    a `.sql` must contain a dump header, a `.zip` must start with `PK`. A 200
    HTML page for `.ssh/id_rsa` is discarded.
  - **Every finding carries the command that reproduces it.** A finding the
    owner cannot verify is a false positive until proven otherwise, and the
    report says so rather than asking for trust.

  The engine is non-destructive by construction: GET requests only, no
  exploitation, no writes, no brute force. `ai pentest hints <target>` prints
  the nmap/nuclei/nikto/testssl commands for the depth this module deliberately
  does not attempt — inventing a worse version of those tools would be a bug,
  not a feature.
- **`pentest` skill.** Teaches the model the gate first: ask for authorisation,
  write the scope, never widen a target, never escalate a finding into an
  exploit, and end with a re-test. It also tells the model to stop and offer
  the loopback self-test when the user cannot name who authorised the test.
- **`ai pentest init|scope|run|hints|skill`.** `run` exits 3 on a refusal so a
  script can tell "out of scope" apart from "nothing found" (exit 0) and
  "findings present" (exit 1).

### Advanced pentest: depth probes, concurrent scanning, and re-test diffing

- **`--advanced` probes**, all still read-only: cookie flags (including
  repeated `Set-Cookie` headers, which a dict silently drops), weak CSP
  (`unsafe-inline`/`unsafe-eval`/wildcard sources), short HSTS `max-age`,
  dangerous HTTP methods advertised by OPTIONS, CORS that reflects an origin
  together with credentials, open redirects via a benign sentinel, source
  backups (`config.php.bak`, `.swp`, editor swaps), debug endpoints (Flask
  console, Go pprof, Spring Boot actuator), missing SPF/DMARC, dangling CNAMEs
  (subdomain takeover), and TLS keys under 2048 bits or signed with SHA-1.

  Two checks send a value the site did not provide — `Origin:
  https://example.invalid` and a `?redirect=` sentinel. They contain no exploit
  payload and change no state; they exist because response headers alone cannot
  prove how a server behaves. The skill now requires the model to describe them
  honestly instead of calling the whole pass "passive".
- **Concurrent, bounded port scanning.** A 37-port pass used to take a minute
  on a filtered host. It now uses 16 workers by default, clamped to 1-64, and
  `--concurrency` plus `--delay` let a production scan stay polite.
- **Multi-host targets.** `ai pentest targets <cidr>` shows the expansion
  without sending anything; `ai pentest scan <cidr>` scans each in-scope host
  and produces one attributable report per host. Two limits stop a typo
  becoming an incident: ranges wider than **256 hosts** are refused, and every
  expanded host is scope-checked individually (`_scan_host` re-checks as
  defence in depth).
- **`ai pentest diff <before.json> <after.json>`** reports fixed, new and
  severity-changed findings separately with the risk delta. Finding identity
  deliberately excludes evidence, so a changed byte count or timestamp does
  not look like a new issue — but a severity change is detected as a change,
  not as remove-plus-add.
- **New report formats:** Markdown (ticket-ready), a self-contained HTML page,
  and SARIF 2.1.0 for code-scanning and SIEM ingestion. `ai pentest report
  <file.json>` re-renders a saved scan offline. Every renderer redacts
  credential-shaped values from evidence before writing them — a report gets
  attached to tickets and pasted into chat, so it must not become a secret
  store.
- **Risk score (0-100)** with named drivers and an explicit note that it is a
  re-test trend indicator, not a CVSS score.
- **`--audit`** writes the scan, its scope reason and the authorising person to
  the same private `~/.ai-cli/audit.jsonl` log as shell commands.
- **`ai pentest hints`** now includes `sslscan` and `dnsrecon` alongside
  nmap/nuclei/nikto.

### Fixed

### Fixed
- **`ai skills match` now finds the skill the user is describing.** The matcher
  counted shared words against one flattened haystack, which failed in both
  directions at once:
  - **Missed real matches.** `nginx returns 502` returned nothing, because no
    word in the query appears in `service-triage`'s text — the trigger said
    "service won't start" and the user said "502". `site is down` and
    `dpkg interrupted` failed the same way. `LOAD_SKILL` was the model's only
    route to a skill, so a user who described the symptom rather than the tool
    got no procedure at all.
  - **Matched the wrong skill.** `why is my network slow` returned
    `llmfit-advisor`, because both contain the word "slow" — one point each,
    tie broken alphabetically. The skill about choosing a model to run outranked
    the skill about diagnosing a network, on a networking question.

  The matcher now scores each `when_to_use` phrase as a unit instead of as
  loose words, and combines three signals that fail differently: trigger
  coverage (did the user describe a symptom the skill names), name overlap (is
  the skill *about* the subject), and description overlap gated on absolute
  support so one shared word in a forty-word description counts for nothing.
  Stopwords and light stemming stop `resolve`/`resolving` and `fail`/`fails`
  from looking like different words. Below a threshold it returns nothing
  rather than a guess: a wrong skill spends the model's attention on the wrong
  procedure, and the failure then looks like a model problem.
- **Trigger phrases with inline alternatives are expanded.** `nginx/apache/redis
  returns 502` was one four-word phrase, so a user who typed one of the three
  names could never match it. Each alternative is now its own trigger.
- **Two skills were missing the vocabulary users actually type.**
  `service-triage` had no way to match a 502, a 503, "site is down", or
  "address already in use"; `network-triage` had no way to match "slow",
  "latency" or "packet loss". Both lists are extended with the symptom words,
  not with tool names.
- `ai skills match` prints the score next to each hit. A bare name list cannot
  answer "why did it pick that one", which is the only question a wrong match
  provokes.

22 matcher cases and 5 behavioural tests are pinned in `tests/test_skills.py`,
including the false positive (`network slow` must not return `llmfit-advisor`)
and the no-guess case.

### Security
- **All four matcher coverage gaps from `docs/security-review-2026-06.md` are
  closed.** These were the findings the second adversarial pass recorded as
  known-but-unfixed; each was a spelling of something the matcher already
  recognised, which is exactly the kind that stays open for a year.
  - **M1 (medium):** `find /home -exec rm {} \;` deleted the same files as
    `find /home -delete` but produced no prompt, because the `-exec` branch only
    matched `rm` with a recursive flag. `_find_danger` now treats `-delete` and
    `-exec rm|shred|unlink|rmdir` as one class, scoped to critical paths so
    `find ~/build -name '*.o' -delete` stays quiet.
  - **M2 (low–medium):** `kill -9 -1` was caught; `killall -9`, `killall5` and
    `pkill -9` were not. `_kill_danger` flags an unconditional signal, or any
    target that is a critical daemon. `pkill -f myscript` and `killall nginx`
    remain unflagged on purpose.
  - **M3 (low):** `systemctl poweroff` was caught, `systemctl stop sshd` was not
    — the second locks a remote user out just as effectively. `_systemctl_danger`
    flags `stop|disable|mask|kill` on a short unit list, case-insensitively
    (unit names are case-insensitive; `NetworkManager` was missed by the first
    version of the rule, which the tests caught). `restart`, `status` and
    stopping a non-critical unit are unaffected.
  - **M4 (informational):** `history -c` is not damage, so gating it would be
    wrong — but passing silently is worse, because the audit log is the control
    that makes autonomous execution reviewable. `notable_reason` records
    `history -c`, `journalctl --vacuum-*` and `shred -u` to the audit log as
    action `notable` and never blocks them. `Decision` gained a `notable` field
    so callers can surface it without a second parse.
- **The new spellings are pinned in CI, not just in tests.** They live in the
  parametrised bodies of `test_dangerous_commands_are_flagged` and
  `test_safe_commands_are_not_flagged`; both bodies are now listed in
  `scripts/review_gate.py::REQUIRED_SAFETY_TESTS`, so deleting the spellings
  fails the build instead of quietly reopening the gap.
- Three helpers were extracted rather than growing `_dangerous_form`, which is
  pinned at 101 lines. The matcher's rule set grew; the function did not.

### Security
- **`ai agent` no longer runs model commands without the safety gate.** The
  launcher defined `run_agent()` twice — once at line 279 with the guard, once
  at line 625 without. Bash keeps the last definition, so the guarded copy was
  dead code and every `ai agent` command went straight to `bash -c` with no
  permission check, no dangerous-command confirmation and no audit record. The
  duplicate is gone and the live loop now calls the same `guard` subcommand as
  `ai linux`. Closes #2, #4.
- **The safety gate is one function, not two copies.** `autopilot.evaluate()`
  returns a `Decision` describing whether a command is allowed and why;
  `ai_helper.py guard` and the `ai auto` step loop both call it. The old
  hand-written sequences could drift, and did: `ai agent` was written without
  one at all. A third copy is now impossible without deleting the function.
- **The shell-function test helper refuses ambiguous input.** `_function_block`
  used `text.index`, which returns the *first* match — so the existing safety
  test inspected the dead guarded `run_agent` and passed while the live one was
  unguarded. It now raises if a function is defined more than once, and a new
  test asserts that every `bash -c "$cmd"` in `ai` sits inside a guarded loop.

### Added
- `docs/mutation-testing.md` — first mutation-testing pass over `permissions.py`
  and `autopilot.py`. 63% of injected mutants were caught before the pass, 68%
  after 16 new tests. The document records the survivors that mattered, including
  a test of mine that passed against mutated code because it targeted the wrong
  function.
- `docs/security-review-2026-06.md` — adversarial second pass with fresh bypass
  attempts. Four matcher coverage gaps recorded as issue #6; the unguarded-path
  architecture problem is confirmed closed.
- `scripts/review_gate.py` gains duplicate-shell-function detection and no longer
  counts `bash -c` inside string literals as an execution site.

### Changed
- `run_autopilot` split from 383 to 315 lines (`_prepare_run`,
  `_restore_resume_state`, `_handle_task_complete`, `_verify_claim`,
  `_reject_premature_claim`). No behaviour change; all 375 tests pass unchanged.

### Developer workflow
- **A code review standard now exists.** `CODE_REVIEW.md` defines the severity
  ladder (🔴 blocker / 🟡 should-fix / 💭 nit), a checklist weighted toward the
  project's real risk surface — the command gate, path policy, secret handling
  and server auth — plus PR size caps, reviewer assignments, turnaround
  expectations and a definition of done. `CONTRIBUTING.md` covers the local dev
  loop and commit conventions; `.github/pull_request_template.md` asks the
  safety questions up front.
- **The countable parts of the standard are enforced in CI.** `scripts/review_gate.py`
  fails the build on a function growing past its pinned length, a new
  command-execution site outside the allow-list, a deleted safety-gate
  regression test, or a committed credential. The allow-lists are measured from
  the current tree and may shrink, never grow — so the rule is "no worse than
  today" rather than a wall of red on day one.

### Security
- **`bash -c 'rm -rf /'` no longer bypasses the dangerous-command prompt.**
  The matcher only looked at the first token, so any shell wrapper, command
  substitution or interpreter one-liner hid the payload. A normalisation pass
  now unwraps `sh -c` / `eval` / `python -c` / `$()` / backticks two levels
  deep and re-checks each form. New rules cover encoded download-and-execute
  (`curl … | base64 -d | sh`), `find -exec`, `xargs`, `cp`/`install` to a block
  device, `file://` reads and cloud metadata endpoints.
- **Obfuscated command names are decoded before matching.** `r''m -rf /`,
  `\rm -rf /`, `$'\x72\x6d' -rf /`, `(rm -rf /)` and `{ rm -rf /; }` all
  reached the matcher as something other than `rm`. A de-obfuscation pass
  collapses quote splicing, backslash escapes, ANSI-C quoting and grouping
  wrappers first. `timeout 5 rm …`, `nice -n 10 rm …` and `xargs -I{} rm …`
  are handled too: those wrappers take an operand of their own, so the parser
  now skips it to find the real command.
- **The model server requires a bearer token.** `ai-server` served
  `/generate`, `/shutdown` and `/cache/clear` to any local process, and its
  `Host` header was unchecked (DNS rebinding). Requests now need a 0600 token
  from `~/.cache/ai-cli/server.token`; non-loopback `Host` values get 403, and
  bodies over 2 MiB get 413. `--no-auth` is refused unless the bind address is
  loopback.
- **Audit logs no longer store secrets, and are owner-only.** The log was
  written 0644 with commands verbatim, so `mysql -p …` and bearer tokens landed
  in a world-readable file. `redaction.py` masks credential-shaped values in
  the command and in `meta`; the log, `permissions.json` and session files are
  now created 0600 before any bytes are written.
- **MCP HTTP URLs are validated against SSRF.** Only `http`/`https` are
  accepted; metadata endpoints and private/link-local ranges are refused unless
  `AI_MCP_ALLOW_PRIVATE=1`, and redirects are not followed. Validation runs on
  save and on every call.
- **Quoted `;` no longer splits a command for the permission parser.**
  `python3 -c "a; b"` was split into two fragments, which hid the code from the
  path scanner and let a one-liner read paths outside the grant. Segments are
  now split quote-aware, and absolute paths inside interpreter one-liners are
  treated as both read and write.
- **`curl file:///etc/shadow` is treated as a local read** instead of an
  unchecked download.

A full write-up, including severity ratings, the threat model and the residual
risks, is in `SECURITY.md`. The 115 regression tests live in
`tests/test_security.py`.

### Added (autonomous runs that actually finish)
- **`ai auto` verifies a `TASK_COMPLETE` claim instead of trusting it.** The
  model is asked for one read-only command that proves the goal; the run only
  counts as done when that check exits 0. A check that needs confirmation or
  would modify the machine is skipped, never executed. `--no-verify` restores
  the old behaviour.
- **Premature completion is rejected.** `TASK_COMPLETE` on a step where no
  command has succeeded yet is refused, the same guard `ai linux` already had.
- **Loop and stagnation detection.** The same failing command is not retried a
  fourth time, and five consecutive failures stop the run with a `STOPPED`
  reason instead of burning the remaining steps.
- **Failure diagnosis.** Errors are classified (missing tool, permission
  denied, disk full, network, missing path) and the model receives a concrete
  hint, so it changes approach instead of repeating itself.
- **New flags:** `--max-time <seconds>` caps wall-clock time, `--timeout`
  sets the per-command timeout, and `--verify` / `--no-verify` control the
  completion check. `ai auto` now exits non-zero when the goal is not
  confirmed, so scripts can rely on it.
- **A real final report:** steps executed, how many failed, whether completion
  was verified, and the exact stop reason.
- `ai agent` gained the same premature-completion guard, repeat-command stop,
  and `--dry-run` support it was missing.

### Fixed
- **The installed wheel could not import `autopilot`.** `audit` and
  `opencode_provider` were imported by `ai_helper`, `autopilot`, `router` and
  `swarm` but were missing from `py-modules`, so `pip install` produced a
  package that raised `ModuleNotFoundError: No module named 'audit'` at
  runtime while the source tree worked fine. Both modules now ship, and a
  packaging test walks the real import graph so the next added module cannot
  be forgotten.
- **`extract_bash_command` kept prose glued to a command.** A model replying
  with a fenced block containing `sudo reboot Now that your system is about to
  be restarted` produced a command with the sentence appended, which changes
  what actually runs (and defeated the dangerous-command matcher). Trailing
  sentence-like runs are now trimmed, while capitalised arguments
  (`grep -r Error /var/log`) and quoted strings are preserved.
- **`ai auto` had two `auto)` branches.** The stale one shadowed the new
  `--dry-run` / `--yes` parser, and removing it dropped the empty-task guard;
  both are fixed and `ai auto` with no task again exits 2 with a usage line.
- **Every skill showed as "unavailable" outside an installed launcher.** The
  binary probe fell back to `sys.argv[0]` and compared its basename with `ai`;
  under `python -m pytest`, a git hook or a container without `ai` on `PATH`,
  `argv[0]` is `pytest`, so `missing binary: ai` was reported for all seven
  bundled skills. `ai` is now treated as always available (this process *is*
  ai-cli), with a regression test pinning the behaviour.
- **Skills needed an indirect `sys` import in tests**, which made `pyflakes`
  depend on test internals. Tests now patch `sys.argv` directly.

### Changed (CI)
- CI is a four-stage pipeline: `lint` → `test` (3.10/3.11/3.12 + macOS) →
  `smoke` → `package`, plus the nightly `recover-full` job.
- The `lint` stage fails the build on committed build artefacts
  (`build/`, `dist/`, `__pycache__/`, `.pytest_cache/`, `*.egg-info/`), which
  previously slipped into the tree.
- The `smoke` stage runs the skills catalogue **without the launcher on
  `PATH`** (`env -i PATH=/usr/bin:/bin`), the exact condition that caused the
  bug above.
- The `package` stage builds sdist+wheel, runs `twine check`, asserts the
  wheel actually contains the seven `SKILL.md` files and `skills.py`, then
  installs the wheel into a clean venv and exercises `discover()`.
- Test steps use `pytest --timeout=120` so a hanging network call can never
  burn a 6-hour runner.

## [6.0.0]

### Fixed (behaviour you can see)
- **The local model now actually follows instructions.** Prompts were built as a
  flat `"System: ... User: ..."` string; they now go through
  `tokenizer.apply_chat_template`, so system/user/assistant roles are separated.
- **`--stream` streams again.** The engine passed a streamer to `generate()` but
  never iterated over it, so output arrived in one block at the end.
- **`--json` works with `--stream`** instead of silently disabling streaming.
- **Prompt text is no longer echoed to stdout**, so `ai --json | jq` parses.
- **`ai --command-only` / `--execute`** no longer return prose ("Certainly! Here
  is...") — command extraction handles `bash`/`sh`/`zsh` fences, `$ ` prompts,
  and rejects question marks and sentence text.
- **Azure-style deprecation warnings** (temperature/top_p passed together with
  `generation_config`) are gone: sampling arguments are only sent when
  `do_sample` is on.
- **The HTTP server no longer dies mid-session.** `do_POST` assigned to module
  globals without `global`, raising `UnboundLocalError` on the second request.
- **`model.generate` crashes on tiny machines** (`self.model is None` inside
  `ai auto`/`ai swarm` local paths) are fixed.
- **`ai helper config` and `ai helper extract`** referenced symbols that did not
  exist (`extract_bash_command` was never imported) — fixed.
- **`ai stop`** also removes the PID file; `/health` distinguishes `loading`
  from `error` so `ai chat` waits for a warming model instead of chattering.
- **`ai --model` after the prompt** no longer swallows the model id, and
  trailing options are parsed instead of leaking into the prompt.
- **The installer no longer breaks the runtime.** It used to uninstall
  `sympy`/`networkx` unconditionally, which makes `transformers>=5` fail with
  `ModuleNotFoundError: No module named 'sympy'` (the import chain
  `torch.fx` → `torch.distributed.tensor` → `symbolic_shapes` needs sympy).
  Slimming now verifies `from transformers import AutoModelForCausalLM` and
  rolls back if the removal broke it.
- **`install.sh` retries dependencies** instead of aborting on the first
  network hiccup, and installs torch from the CPU-only wheel index (~180 MB
  instead of ~3.3 GB of CUDA libraries).

### Changed
- Default model is `Qwen/Qwen2.5-1.5B-Instruct` (the 0.5B model produced
  incoherent Persian), default temperature 0.7, default `--max-tokens` 300.
- Bare `ai` with a TTY now prints usage instead of blocking on `cat`.
- `ai bench` uses the same generation path as everything else.
- `install.sh` writes `env.sh` next to the launcher, so `ai` finds the venv
  without relying on a fixed PREFIX.
- `doctor` reports hardware (CPU/RAM/CUDA) and distinguishes required vs
  optional modules.
- `ai init` offers local/opencode/blockrun, real model trade-offs, and a reply
  language that is stored in config (`AI_LANGUAGE`).

### Added — skills
- **A skills subsystem.** `skills.py` loads `SKILL.md` packages (front matter
  plus Markdown body) from `skills/` in the repo, `~/.ai-cli/skills/`, and any
  `AI_SKILLS_DIR` paths. The catalogue is injected into the system prompt, so
  the model can pick a skill; the agent can request one mid-loop with
  `LOAD_SKILL <name>` and receives the full body once.
- `ai skills list|show|match|run|install|remove|dir`.
- Seven bundled playbooks: `disk-triage`, `service-triage`, `log-dig`,
  `network-triage`, `package-repair`, `backup-restore`, `llmfit-advisor`.
  `disk-triage` ships `scripts/disk-report.sh`, referenced as `{SKILL_DIR}`.
- Skill variables `{SKILL_DIR}`, `{AI_BIN}`, `{CWD}`, `{HOME}`; unmet
  `metadata.requires.bins` mark a skill unavailable instead of failing.
- `AI_SKILLS_OFF=1` disables injection; `ai skills` works with no model,
  no server and no network.
- 17 tests for parsing, rendering, install/remove and the launcher path.

### Fixed — after the 6.0.0 pass
- **`--port` was documented but not parsed**, so `ai serve --port 8799` failed
  with "unknown option"; it now sets `AI_SERVER_PORT` for every subcommand.
- **`ai_client.server_url()` ignored `AI_SERVER_PORT`**, so a server started on
  a non-default port was unreachable ("Connection refused" while `/health`
  answered with curl). `AI_SERVER_URL` > `AI_SERVER_PORT` > 8787.
- **`ai agent` gave up while the model was still loading**: it waited 240 s
  total and then fell back to a one-shot run, which also failed. It now waits
  up to 10 minutes and only breaks early when the server is really gone.
- **Agent could loop on `LOAD_SKILL`**: a repeated request now forces a command
  instead of consuming iterations.
- **`install.sh` slimming** is verified against the real import path
  (`transformers.pipeline`) and rolls back; bundled skills are installed too.

### Added
- `--dry-run` for `ai agent` / `ai linux` (preview each step).
- `ai config set language Persian`, `--provider blockrun`.
- Tests that execute the real launcher: arg parsing, stdin, config roundtrip,
  session/prompt/perms commands, version sync with `pyproject.toml`.
- HTTP server tests (health, caching, command-only, bad JSON, shutdown).
- Engine tests for chat templating, greedy vs sampled decoding, and cleanup.

### Packaging (so a fresh clone and `pip install` both work)

- **`pip install .` lost the bundled skills**: the wheel only carried the
  `.py` modules, so `ai skills list` on an installed copy was empty. The seven
  skill folders are now declared in `pyproject.toml` (`data-files` →
  `lib/ai-cli/skills/…`) and `skills.py` also scans that directory.
  Two regression tests fail if a skill folder is added without being shipped.
- **`skills` is now importable after install**, so helper scripts and tests
  can `import skills` instead of relying on the working directory.
- `MANIFEST.in` ships the docs, `install.sh`, `run` and `requirements.txt` in
  the sdist.
- **CI now smoke-tests skills** (`list`, `dir`, `show`, `match`) on a runner
  with no model, no server and no network.

## [5.17.0]
- installer line audit: `HOME` under `set -u`, `pip check`, curl retry, shell-quoted generated env, PATH notice

## [5.16.0]
- fixed `curl .../install.sh | bash`: safe `BASH_SOURCE`, remote repo archive, no `set -u` crash
- support `AI_CLI_REPO_URL`, `AI_CLI_REPO_REF`, `AI_CLI_REPO_ARCHIVE_URL`, `AI_ENV_FILE`
- install every Python module; custom `PREFIX` env detection

## [5.15.0]
- advanced append-only hash-chained restoration audit
- `ai recover-audit-verify`, `recover_report.audit_chain`, MCP `recover_audit_verify`
- invalid JSON/prev_hash/event_hash/tampering reported; no hiding
- full self-test verifies chain
- CI no longer assumes `opencode2`; environment-independent test

## [5.14.0]
- `recover-ci-summary`: GitHub step summary + JSON artifact + stderr + duration + commit + original guarantee/limits
- failure `::error` notification + exit 1; success `::notice`
- pinned GitHub Actions to immutable SHAs; `concurrency` cancellation; artifact always upload

## [5.13.0]
- scheduled CI `recover-full`: `ai recover-test --full` on cron 03:17 UTC
- `workflow_dispatch`, isolated sandbox, Pillow, no external inpainting model required

## [5.12.0]
- `ai recover-test --full [dir]`: isolated end-to-end self-test
- cancellation + resume, rollback, retention, encrypted backup, hardlinks, directory restore, corrupted image, optional inpainting, MCP
- optional `inpainter` injection; external HF inpainting not claimed/live-tested
- honest `original_guaranteed=false`, known limits, sandbox cleanup, no hidden failures
- MCP `recover_test(full=true)`

## [5.11.0]
- Real `ai resume [checkpoint-file] [extra-steps]` for ai auto
- Atomic checkpoint before every action; PRECHECK / ALLOW / PLUGIN / TOOL / shell / DONE
- checkpoint restores goal/context/steps/next_step/max_steps/timeout/provider/model
- success/cancelled checkpoints archived; active checkpoint retained for resume
- `ai protect --keep N`, `backups-prune`, `backups-gc`, `backups-diff`, `recover-report`
- scheduled `protect-watch`: polling + hardlinks + retention + optional encryption + `protect-schedule`
- restoration audit: history, hash before/after, original hash, rollback-ready + rollback version/command
- honest optional AI inpainting only for damaged images; never claims original guarantee
- hardened MCP recover-server: notifications, ping, protocol negotiation, invalid params, unknown tools, no crashes

## [5.10.0]
- ai recover-server: MCP recovery server (stdio JSON-RPC) exposing protect/backup/recover/verify/salvage/verify_all/recover_all/recover_test
- ai protect-smart: incremental backup (only re-protect changed files by hash)

## [5.9.0]
- ALL 7 recovery enhancements:
  1. ai reconstruct (best-effort + optional AI inpainting, honest)
  2. ai protect-watch (pure-Python continuous protection)
  3. Space-efficient hard-linked versioning (ai protect-hard, rsnapshot-style)
  4. Checkpoint/resume for ai auto
  5. ai encrypt-backup / decrypt-backup (openssl AES-256-CBC, password not stored)
  6. ai recover-test end-to-end self-test
  7. Recovery tooling exposed consistently

## [5.8.0]
- Auto-Protect: ai auto snapshots working dir before executing
- `ai verify-all` / `ai recover-all`
- custom plugins in autopilot + restored safety

## [5.7.0]
- Protect + Recover for any file type (not just images)
- ai protect/backup/recover/verify/salvage/backups
- Snapshots before change + restore to original + integrity check
- Pure-Python magic-byte detection, truncation checks, hash match
- Honest: truly-lost data cannot be restored without backup; salvage readable bytes

## [5.6.0]
- Explicit permission system for system folders (~/.ai-cli/permissions.json)
- `ai grant`, `ai revoke`, `ai grant-system`, `ai perms`
- Read/write grants + OS-level access check + audit (nothing hidden)

## [5.5.0]
- Added custom tool plugins (~/.ai-cli/tools/): ai plugins list|run
- Autopilot can call `PLUGIN <name> [args]`
- Correct arg capture + no model load for plugin commands

## [5.4.0]
- Added `ai doctor --json` machine-readable health report
- Verified real packaging: `pip install .` builds ai-cli wheel successfully

## [5.3.0]
- Added smart model router (`ai any`): local -> opencode -> blockrun fallback chain
- Added `ai usage` local stats (no uploads)
- Fixed os shadowing in ai_helper

## [5.2.0]
- Added persistent memory (memory.py) across sessions
- `ai memory add|list|search|clear`
- Relevant memories auto-injected into agent context

## [5.1.0]
- BlockRun: all free chat models listed (8), live catalog from /api/v1/models
- `ai models` now shows both OpenCode + BlockRun free models (19 total)

## [5.0.0]
- Added BlockRun free cloud provider (no key, no wallet, OpenAI-compatible)
- `ai --provider blockrun` and `ai -m blockrun/<model>`
- 8 free open-source models via https://blockrun.ai/api/v1/chat/completions

## [4.9.0]
- Added `ai explain <command>` using 110-command KB + model
- Fixed deprecated torch_dtype -> dtype for transformers v5

## [4.8.0]
- Added `ai config` CLI: show|get|set|path|reset|init (manage ~/.ai-cli.json)

## [4.7.0]
- Safe autonomous execution: audit log (audit.py) + `ai history`
- `--dry-run` for `ai auto` — preview plan without executing
- `--confirm=none|destructive|all` confirmation policy
- Rollback snapshot (git stash) + `ai rollback`
- Nothing hidden: every shell/MCP action logged

## [4.6.0]
- Connected MCP tools into Autopilot: `TOOL <server> <name> <json-args>` (infinite tools)
- Fully automatic mode now uses MCP tools + shell together
- Added autopilot MCP test (76 tests total)

## [4.4.0]
- Code quality: ruff auto-fixed 43 issues (import sorting, style, safety)
- All 75 tests still pass, pyflakes + ruff clean
- Verified real end-to-end after linting

## [4.3.0]
- Fixed `ai test` finding test suite (was `/usr/local/lib/ai/../tests`)
- Added `ai test` self-test mode
- Clean error handling: provider failures show `Error: ...` not raw tracebacks
- OpenCode failures no longer dump stack traces to users

## [4.2.0]
- Added `ai test` self-test command
- Added context windowing (`truncate_history`) for chat + autopilot
- Added retry with exponential backoff for transient OpenCode errors
- OpenCode session handling preserved across retries

## [4.0.0]
- Added `./run` — smart single entry point: no need to know which file to execute
- `./run` with no args opens an interactive menu; `./run "task"` talks to AI directly
- `./run --setup` runs full install + interactive configuration
- Updated README with one-line start instructions

## [3.9.0]
- Fixed all pyflakes issues: unused imports, redefinitions, unused globals
- Fixed critical async model loading: `PIPE` was never assigned in `--no-warmup` mode (server broken)
- Fixed server `global` declarations (CACHE_HITS/MISSES assignments)
- Fixed f-string without placeholders in opencode_provider
- All 75 tests pass, pyflakes clean, all CLI paths verified

## [3.8.0]
- Added `ai auto` — FULLY AUTOMATIC mode: give a goal, it plans, executes commands, observes output, self-corrects and finishes
- No manual command typing needed — just `ai auto "what you want"`
- Added command validation to reject prose/questions emitted as commands
- Added 8 autopilot tests (75 tests total)

## [3.7.0]
- Added MCP (Model Context Protocol) client — access to infinite tools
- `ai mcp list|add|call` — connect stdio and HTTP MCP servers
- Pure stdlib JSON-RPC implementation (no extra dependencies)
- Added 9 MCP tests (67 tests total)

## [3.6.0]
- Added `ai swarm` — parallel sub-agents (planner → N workers → merged result)
- Added automatic local-model fallback when OpenCode free-tier limit is hit
- Added `rate_limit.py` for free-limit awareness (retryAfterMs parsing)
- Fixed CPU dtype mismatch (forced float32 on CPU)
- Added 9 tests for swarm/rate-limit (58 tests total)

## [3.5.0]
- Added `ai prompt` reusable template system (`list|save|show|delete|run`) with `{{var}}` placeholders
- Added `-f/--file` to attach file contents directly to a prompt
- Added `--output` to write responses directly to a file
- 49 tests pass

## [3.4.0]
- Added `ai init` — interactive setup wizard (inspired by `alphacode --wizard`)
- Added `--output <file>` to write AI responses directly to a file
- Added `wizard.py` module with provider/model/temperature prompts
- Added 9 tests for config and wizard (49 tests total)

## [3.3.0]
- `--session <id>` flag now wired to OpenCode provider (persistent cloud chat)
- `--no-failover` flag to disable automatic cloud fallback
- Free-tier usage-limit detection (HTTP 429 / `FreeUsageLimitError`) with clear message
- Automatic model switching when a free model hits its usage limit
- Session IDs auto-prefixed with `ses` for OpenCode compatibility

## [3.2.0]
- Added `ai_config.py`: persistent configuration via `~/.ai-cli.json` (env vars override)
- Added automatic failover: if local model fails, falls back to free OpenCode cloud model
- Provider routing now fully wired: config file `provider`/`model` respected
- Auto-detect OpenCode models from config as well as `-m` flag

## [3.1.0]
- Auto-detect OpenCode models: `ai -m opencode/<model> "prompt"` works without `--provider`
- Live model catalog from `https://opencode.ai/inference/v1/models` with 1h cache
- Added persistent OpenCode session support (`--session`) for chat continuity
- Added 9 unit tests for the OpenCode provider (40 tests total)

## [3.0.0]
- Added OpenCode free-model provider (`opencode_provider.py`) — 11 free models, no API key
- New `ai models` command lists all free models
- New `--provider opencode` flag switches to free cloud models
- `ai -m <opencode-model> --provider opencode "prompt"` works end-to-end
- `ai_helper.py` routes OpenCode models through the local `opencode` CLI
- Works via OpenCode headless CLI (`opencode run --format json`), cost $0

## [2.9.0]
- Added `ai_helper.py`: unified Python helper (0.27s vs 14s cold start) — no torch/transformers import for bookkeeping
- Bash launcher now uses one helper instead of 3-5 inline Python processes per chat turn
- Server starts HTTP immediately and loads model in a background thread (health responds in 0.06s vs 21s)
- Installer removes unused sympy/networkx after install (~110 MB storage saved)
- 39 tests pass

## [2.8.0]
Inspired by AlphaCode (alphacli.github.io):
- Added `ai doctor` — full system health diagnostics (Python, modules, server, paths, tools)
- Added persistent chat sessions with auto-save and `ai --resume [name]`
- Added `ai session list|show|delete` for session management
- Chat sessions survive crashes and restarts

## [2.7.0]
- Added `ai bench [tokens]` — measures real tok/s, stores results locally (no uploads)
- Added `ai shell [bash|zsh|fish] [path]` — generates shell integration with aliases
- Added `ai kb build|show [path]` — offline help index for all 110 catalogued commands
- Added `ai --command-only` — prints the generated command without executing it
- Added `ai --execute --dry-run` — previews the command before running it
- Server: protected `_send()` against BrokenPipeError, unified command extraction
- Improved `extract_bash_command` with `$ `-prefix and plausible-command heuristics
- Added 39 unit tests (up from 38)

## [2.6.0]
- FIXED: server now honors conversation history (chat no longer loses context)
- FIXED: prompt composition no longer duplicates User/Assistant role markers
- FIXED: prompt echo stripping only triggers on a real prefix match
- Added LRU response cache (`ai cache` / `ai cache clear`) — repeated prompts are ~400x faster
- Added server warmup and `/cache` stats endpoints
- Fast health checks via curl (10ms instead of ~500ms Python spawn)
- Unified bash/Python command extraction into one source of truth
- Added `pyproject.toml` for modern packaging; CPU-only torch pinned in requirements
- 38 unit tests (up from 31)

## [2.5.0]
- Installer now uses the official CPU-only PyTorch index instead of default PyPI
- Avoids downloading ~4.5 GB of unused NVIDIA CUDA libraries on phones/CPU-only hosts
- Updated manual install docs with the CPU-index command
- Reduces venv size from ~5.7 GB to ~1.1 GB (all NVIDIA CUDA packages eliminated)
- Added install retry logic with import verification for flaky mobile networks

## [2.4.0]
- Added `linux_kb.py`: curated knowledge base of 110 Linux commands across 13 categories
- Task-based retrieval injects only relevant command references into the agent context
- Linux Expert Agent is now distribution-aware (detects apt/dnf/pacman/apk)
- Added command output summarization to keep agent context small
- Added 12 new unit tests (31 total)

## [2.3.0]
- Reworked `install.sh` to use an isolated virtualenv (fixes PEP 668 and "regex has no RECORD file" errors)
- Added `--ignore-installed` fallback for Debian-packaged Python modules
- CLI now uses the venv interpreter via `AI_PYTHON` / `env.sh`
- Installer copies all modules including the server and Linux expert helpers

## [2.2.0]
- Added a persistent local model server (`ai serve`) — loads the model once instead of every call
- Agent/chat/generate modes now reuse the server automatically (~12x faster steps)
- Added `ai stop` to shut the server down
- Added thread-safe generation lock and stdlib-only HTTP client (`ai_client.py`)
- Added `generate_with_pipe` helper and 5 server/client unit tests (19 total)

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
