# Repository instructions for AI agents

## How to handle every request

- **Language must never decide whether the work gets done.** The user gives
  tasks in Persian or in English — both are equally valid instructions. Do not
  ask for clarification, translation, or restatement just because of the
  language. Reply in the language the user used, but carry out the task fully.
- **Carry it through to the end.** Finish the whole job in this session:
  implement, test, verify, document, commit and push. Do not stop at a plan, a
  partial scaffold, or "let me know if you want me to continue". If something
  genuinely blocks completion, state the exact blocker and what was already
  done — never silently leave the work half-finished.
- **Advance and optimise beyond the literal ask.** A request is the minimum
  acceptable result, not the ceiling. Look for the adjacent thing that is
  broken, slow, repetitive or missing, and improve it in the same pass —
  without inventing luxury features or widening scope into unrelated parts of
  the repository. Prefer measured improvements (tests, benchmarks, gates)
  over speculative polish. Say what was improved and why.
- **Always offer improvement suggestions.** At the end of every task, give
  concrete, prioritised suggestions for making the project better. Base them
  on evidence from the actual tree (tests, gates, docs, CI, measurements) —
  never generic advice. Separate quick wins from larger work, state why each
  matters, and do not repeat a suggestion the user has already declined.
  When a suggestion is cheap and clearly correct, implement it in that same
  pass instead of merely listing it.

## Workflow: finish → verify → commit → push

After **every** completed task in this repository, do not stop at writing files:

1. Run the checks (`python3 -m pytest tests`, `python3 scripts/review_gate.py`,
   `python3 -m pyflakes <changed files>`, `bash -n ai` when `ai` changed).
2. Stage the changed files and commit them with a conventional commit message
   (`feat:`, `fix:`, `docs:`, `security:`, `test:` …).
3. Push the commit to `origin` on the current branch.

Never leave completed work uncommitted or unpushed. If a push fails (network,
auth, conflict), fix it or report the exact error — do not silently skip it.

This applies to small changes too, including documentation-only edits.

`origin` uses SSH with a repo deploy key (`/root/.ssh/id_ed25519_ai_cli`,
registered as "ai-cli automation"). The GitHub CLI OAuth token lacks `workflow`
scope and cannot push CI file changes, so do not switch the remote back to
HTTPS. Verify with `git status -sb` — it should read `## main...origin/main`.

## Working preferences (user)

- **Never delete anything until certain.** Deletion requires evidence
  (no references in code/tests/CI/docs, not part of packaging) plus the
  checks still passing afterwards. When in doubt, keep the file and say why.
- **Write advanced, optimised code.** Prefer clean, efficient, well-typed
  implementations over quick patches; measure before/after when it matters.
- **Use many agents for independent work.** Split parallelisable jobs
  (status checks, exploration, review, tests) across sub-agents in one
  round instead of doing them serially.

## Dev sandbox pitfalls

- The workspace `.git` is a stub, not a real repository: terminal `git
  status` fails and tests that run `git archive` (`tests/test_installer.py`)
  fail locally but pass on CI. Commit through the app's commit tool only.
- The commit tool's confirm dialog grows with the commit message, and on a
  phone viewport a multi-line body pushes the confirm button off-screen.
  Keep commit messages to one short line; put the detail in the code/PR.
- Running the whole `pytest tests` suite in the sandbox gets OOM-killed
  (~300 s, no output). Use `python3 scripts/review_gate.py` instead — it runs
  mypy over every module plus a fast pytest subset and is the real gate.
- The optional `openai` SDK is not a project dependency. Install it into
  `venv` (`venv/bin/python -m pip install openai pytest`) only when working
  on `examples/openai_sdk_client.py`; its tests skip when it is absent.
- Recovery/encryption tests need the `openssl` binary; run `apk add
  openssl` once in a fresh sandbox or `tests/test_recovery_quality.py` and
  `tests/test_recover_full.py` fail.
- Pushing a *nested* checkout (e.g. `dzkj-phonerepairtools/`) from the shell
  cannot work: it has no credentials, and without `GIT_TERMINAL_PROMPT=0` git
  blocks on the HTTPS username prompt until the tool call is killed — which
  looks like an OOM kill but is not. Run
  `GIT_TERMINAL_PROMPT=0 git push` to get the real error immediately. Only
  the app's commit tool can push, and only for this repository.

## dzkj-web (offline repair studio demo)

- Plain HTML/CSS/JS, no build step. Run it with
  `python3 -m http.server 8080 --bind 127.0.0.1 --directory dzkj-web`.
- `dzkj-web/selftest.html` is the check: 23 assertions over the catalog,
  board builder, BoardView parser, diagnosis scoring and a canvas pixel
  probe. Open it in the browser and read "ALL PASS".
- Changing `js/data.js` device counts breaks the selftest on purpose — update
  the expected numbers there when the catalog grows.

## Environment Variables for Development

| Variable | Values | Description |
|----------|--------|-------------|
| `AI_CLI_LITE` | `0`, `1`, `auto` (default) | Controls installer behavior: `1` = skip torch/transformers download (fast, no local models); `0` = force full install with local model support; `auto` = try full install, fallback to lite on failure. |
| `AI_SERVER_TOKEN` | string | Auth token for ai_server. Empty = no auth required. |
| `AI_RATE_LIMIT_ENABLED` | `0`, `1` (default) | Enable/disable rate limiting on server. |
| `AI_RATE_LIMIT_WINDOW` | seconds (default `60`) | Time window for rate limiting. |
| `AI_RATE_LIMIT_MAX_REQUESTS` | int (default `10`) | Max requests per window per IP. |
| `AI_DTYPE` | `float32`, `bfloat16`, `float16` | Compute dtype for local models (requires torch). |
| `AI_MODEL`, `AI_PROVIDER`, `AI_TEMPERATURE`, `AI_TOP_P`, `AI_MAX_TOKENS`, `AI_SYSTEM`, `AI_LANGUAGE` | various | Default model parameters for CLI and server. |
| `AI_SANDBOX` | `auto` (default), `bwrap`, `systemd`, `rlimit`, `off` | OS sandbox for model commands (`sandbox.py`); on by default, `off` opts out. |
| `AI_SANDBOX_NETWORK` | `1`, `0` (default) | Allow network inside the sandbox. |
