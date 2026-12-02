<!--
Read CODE_REVIEW.md before filling this in. The questions below exist because a
reviewer cannot see your reasoning from the diff alone.
-->

## What this changes

<!-- One paragraph. What was wrong / missing before, and what the code does now.
     "Fixes bug" is not a description; say what the bug was. -->

## Why this way

<!-- The alternative you rejected and why. Skip only if there was no choice. -->

## Risk classification

- [ ] **Safety-relevant** — touches a command gate, path policy, secret handling, or server auth
- [ ] **Behaviour change** — user-visible output, exit codes, or defaults change
- [ ] **Bug fix**
- [ ] **Refactor only** — no behaviour change intended
- [ ] **Docs / CI / packaging only**

### If safety-relevant, answer these

<!-- Delete this block if not applicable. -->

- Which gate does it touch? `permissions.check_command` / `dangerous_reason` /
  `redaction` / `server_auth` / `audit` / `mcp_client` / `install.sh`
- Does any model-proposed command now reach a shell without passing all of
  permission check → dangerous-command confirmation → audit? **Yes / No**
- Does the shell-execution count change? (`shell=True`, `bash -c`, `os.system`,
  `eval`, `exec`) — if it grows, why can't `shell=False` with an argument list work?
- How did you verify the gate holds? <!-- a test name, or the command you ran -->

## Tests

- [ ] Added or updated tests for the new behaviour
- [ ] For a bug fix: **confirmed the new test fails without the fix**
- [ ] No test requires network, a model, or torch
- [ ] `python3 -m pytest -q tests` passes locally
- [ ] `python3 -m pyflakes *.py tests/*.py` is clean

<!-- Paste the pytest summary line: "345 passed in 11.31s" -->

## Compatibility

- [ ] Python 3.10 still works (CI tests it)
- [ ] `--dry-run` still executes nothing
- [ ] No new required dependency <!-- if there is one, justify it: torch is 2 GB and lazily imported for a reason -->
- [ ] `CHANGELOG.md` updated under `[Unreleased]` for user-visible changes

## Reviewer checklist

<!-- Reviewer: tick what you actually verified. Do not tick what you assumed. -->

- [ ] I read the description before the diff, and they agree
- [ ] Safety gates (§3.1 of CODE_REVIEW.md) checked — every model-proposed command path still passes the full gate
- [ ] New behaviour has a test that would fail if the behaviour regressed
- [ ] Errors produce a clean message and a sensible exit code, not a traceback
- [ ] Duplication / naming / structure acceptable for the size of the change
- [ ] No 🔴 or open 🟡

**Severity of remaining comments:** none / nits only

<!--
Reviewers: use 🔴 blocker, 🟡 should-fix, 💭 nit, ❓ question, ✅ praise.
Do not use 🔴 for taste — see §2 of CODE_REVIEW.md.
-->
