# Code Review Standards

How we review code in `ai-cli`. This document is normative: if a change breaks a
rule here, the review says so and points at the rule.

**Why this exists.** Our quality is inconsistent because review currently depends
on who happens to look and how much time they have. The fix is not "review
harder" — it is making the mechanical parts automatic and the judgement parts
explicit, so a reviewer spends their attention on design and safety instead of
on syntax that a linter already caught.

---

## 1. What review is for

`ai-cli` executes model-generated shell commands on a user's machine. That single
fact sets our review priorities. In order:

1. **Does it weaken a safety gate?** The permission check, the dangerous-command
   matcher, secret redaction, and server auth are the product's security model.
   A change that lets a command reach the shell without passing them is a blocker,
   always, no matter how small the diff.
2. **Is it correct?** Including the boring cases: empty input, missing file,
   no model installed, `--dry-run`, Python 3.10.
3. **Can the next person change it safely?** Clear names, a test that fails if
   the behaviour breaks, and a reason in the commit message.
4. **Does it fit the existing shape?** A second way to do something we already
   do is a maintenance cost we pay forever.

Performance matters far less here than in a server product — most code paths are
single-shot CLI work. We review it, but we do not block on micro-optimisation.

---

## 2. Severity ladder

Every review comment carries one of these. Reviewers must use them; "looks fine
apart from some stuff" is not a review.

| Marker | Meaning | Effect on merge |
|---|---|---|
| 🔴 **Blocker** | Security hole, data loss, incorrect behaviour on a normal path, or a broken contract | **Blocks.** Must be fixed or the PR closed |
| 🟡 **Should fix** | Real defect on an edge path, missing test for changed behaviour, unclear design | Blocks by default; author may defer with a filed issue and reviewer agreement |
| 💭 **Nit** | Style, naming, wording, alternative approach | Never blocks. Author may ignore |
| ❓ **Question** | Reviewer does not understand the intent | Blocks until answered — usually reveals a 🟡 |
| ✅ **Praise** | Something genuinely well done | — |

**Rule: reviewers do not use 🔴 for taste.** If you would not revert the code for
it, it is not a blocker. Inflating severity is how a review process loses
credibility and then gets ignored.

---

## 3. Review checklist

The reviewer works through this. Not every line applies to every change — use
judgement, but do not skip a section silently.

### 3.1 Safety gates (🔴 by default)

This is the section that matters most, and the one a generic checklist would miss.

- [ ] **Every new path that runs a model-proposed command goes through the
      guard.** Concretely: `permissions.check_command()` for path grants, then
      `dangerous_reason()` + `confirm_dangerous()`, then `audit.record()`. A new
      `subprocess` / `bash -c` / `os.system` call on model output that skips any
      of these is a 🔴.
- [ ] **Shell execution is never introduced where it was absent** without a
      comment explaining why `shell=False` with an argument list is not possible.
      There are 10 `shell=True` sites today; that number should not grow casually.
- [ ] **`eval` / `exec` / `pickle.loads` / `yaml.load` on untrusted input** —
      absent. (`model.eval()` in `ai_engine.py` is torch and is fine.)
- [ ] **Path handling**: user- or model-supplied paths are resolved
      (`Path.resolve()`) before comparison, so `../` and symlinks cannot escape a
      grant.
- [ ] **Secrets**: anything written to `~/.ai-cli` or `~/.cache/ai-cli` uses
      `redaction.write_private` (mode 0600). Anything logged goes through
      `redaction.redact()` first.
- [ ] **Server changes**: new HTTP routes require the bearer token and a
      loopback `Host` header. `--no-auth` stays refused on non-loopback binds.
- [ ] **New network egress** (a new provider, a new download) documents its
      target and cannot be pointed at a user-supplied URL without validation —
      see the SSRF checks in `mcp_client.py`.

### 3.2 Correctness

- [ ] The change does what the PR description says, and the description is
      accurate. If they disagree, the description is wrong or the code is.
- [ ] Empty / missing / malformed input is handled. `ai` must never traceback at
      the user; a clean error and exit code is required.
- [ ] Exit codes are meaningful (0 success, non-zero failure) — shell callers in
      `ai` branch on them.
- [ ] `--dry-run` still executes nothing and still reports what it *would* do.
- [ ] Python 3.10 compatibility. CI tests 3.10; `tomllib`, `X | Y` at runtime in
      evaluated position, and `match` need guarding or a floor bump.
- [ ] Nothing depends on network, a model, or torch in the unit-test path. CI has
      none of them; a test that needs them is a portability bug.

### 3.3 Tests

- [ ] **Behaviour change ⇒ test change.** A PR that changes behaviour and touches
      no test is a 🟡 at minimum.
- [ ] **Bug fix ⇒ regression test that fails before the fix.** State in the PR
      that you confirmed it fails on the old code. This is how we stop the same
      bug coming back; the security fixes are pinned this way and it is why they
      stayed fixed.
- [ ] Tests assert behaviour, not implementation. `assert "blocked" in out` is
      better than asserting on an internal variable name.
- [ ] Adversarial cases for the matcher: when `dangerous_reason()` changes, the
      PR adds *new* bypass attempts, not only the ones it was written for. A
      matcher validated against its own test cases looks complete and is still
      bypassable — we learned this the hard way.
- [ ] New tests are named for the behaviour (`test_dangerous_commands_are_flagged`)
      and carry a one-line docstring when the name is not enough.

### 3.4 Design and maintainability

- [ ] No new module without a module docstring explaining *why it exists*. All 33
      modules have one; keep it that way.
- [ ] Functions stay under ~50 lines where practical. 19 exceed it today, the
      worst being `run_autopilot` at 383 — do not add to that list without saying
      why in the PR.
- [ ] Duplicated logic is called out. The permission/danger block is currently
      hand-written twice (`ai_helper.py` guard, `autopilot.py` loop); a third copy
      should be extracted instead of pasted.
- [ ] Broad `except Exception` is justified. Swallowing is acceptable for
      best-effort cleanup (temp file removal); it is not acceptable around the
      safety gates, where a swallowed error must fail *closed*.
- [ ] Public functions have type hints. 543 of 958 definitions are annotated;
      new public API should be.
- [ ] No dead code, commented-out blocks, or `TODO` without an owner. There are
      zero `TODO`s in the tree today.

### 3.5 Shell (`ai`, `install.sh`, `skills/**/*.sh`)

- [ ] Quoting: every expansion is quoted unless word-splitting is intended.
- [ ] `set -euo pipefail` where the script's error semantics allow it.
- [ ] No `eval` on model output. `bash -c "$cmd"` is permitted **only** after the
      guard, and only in the three places that already do it.
- [ ] `bash -n` passes (CI enforces this).

---

## 4. The process

### 4.1 Size limits

Review quality collapses as diffs grow. These are hard caps, not aspirations:

| Change size | Expectation |
|---|---|
| ≤ 400 changed lines | Normal review |
| 400–800 lines | Explain in the description why it is one PR; expect a slower review |
| > 800 lines | Split it. Exception: mechanical changes (renames, formatting) or a single-file rewrite the description justifies |

Generated files (`build/`, `dist/`, lockfiles) do not count toward the limit but
should not be committed at all.

### 4.2 Branch and commit conventions

Branches: `<type>/<short-slug>`, e.g. `fix/installer-agent-safety`,
`security/command-gate`.

Commits follow the convention already in the history:

```
<type>(<scope>): <imperative summary, lower case, no full stop>

Why this change exists, what was wrong before, and anything a reader of the
diff alone would not know. Wrap at 72 columns.
```

Types in use: `feat`, `fix`, `security`, `test`, `docs`, `ci`, `refactor`,
`perf`, `build`, `chore`. `security:` is reserved for changes to a trust
boundary and always gets a security reviewer.

The body is not optional for anything non-trivial. Our best commits explain the
bug, not just the patch.

### 4.3 Turnaround and expectations

- **First response within one business day.** A review that arrives after three
  days is a review that arrives after the author has moved on.
- **The reviewer reads the PR description before the diff.** If the description
  does not say what problem is being solved, request one instead of reverse-
  engineering it from the code.
- **Review the whole diff in one pass.** Drip-feeding comments across rounds
  wastes the author's time and is discouraged.
- **Authors respond to every comment** — fixed, or a reasoned "not doing this
  because…". Silence is not a resolution.
- **Approval means "I would ship this."** Not "I skimmed it." If you did not
  read part of it, say which part.

### 4.4 Who reviews what

| Change | Reviewers required |
|---|---|
| Anything touching `permissions.py`, `autopilot.py` command matcher, `redaction.py`, `server_auth.py`, `audit.py`, `mcp_client.py` | **1 security reviewer** + 1 general reviewer |
| `ai` launcher, `install.sh`, anything that runs a shell command | 1 general reviewer who explicitly checked §3.1 |
| Packaging (`pyproject.toml`, `MANIFEST.in`) | 1 reviewer who confirms the wheel still contains the skills (CI checks this) |
| Docs, changelog | 1 reviewer |
| `llmfit/` | Per `llmfit/CONTRIBUTING.md` (upstream Rust project) |

If there is only one person available, that person reviews and the PR records
`self-reviewed, no second reviewer available` — an honest record beats a fake
approval.

### 4.5 Definition of done

A PR is mergeable when all of these are true:

1. CI is green — `lint`, `test` (3.10/3.11/3.12), `smoke`, `package`.
2. No open 🔴 or unresolved 🟡.
3. Every new behaviour has a test, or the PR says why it cannot.
4. `CHANGELOG.md` has an entry under `[Unreleased]` for anything user-visible.
5. The description matches what the code actually does.
6. For safety-relevant changes: the PR states which gate it touches and how it
   was verified.

---

## 5. Security review triggers

Escalate to the security reviewer — do not self-approve — if the diff does any of:

- adds or modifies a `subprocess`, `os.system`, `os.exec*`, `bash -c` call;
- changes `dangerous_reason`, `_dangerous_form`, `_normalized_forms`,
  `_deobfuscate`, or `valid_command`;
- changes `check_command`, `split_segments`, or `_path_candidate`;
- writes a new file under `~/.ai-cli` or `~/.cache/ai-cli`;
- adds an HTTP route or changes auth/Host handling in `ai_server.py`;
- adds a network request to a URL that is not a hard-coded constant;
- touches `install.sh` (runs as the user, often with elevated expectations).

The PR template asks about these directly so they are not missed.

---

## 6. How to write a comment

Be specific about location, specific about the risk, and concrete about the fix.

> 🔴 **Safety gate bypass in the new agent loop**
> `ai:681` — `run_agent` executes `bash -c "$cmd"` without calling the guard.
>
> **Why:** model output reaches the shell unfiltered, so `rm -rf /` runs without
> the confirmation prompt that `ai auto` and `ai linux` enforce. This is the exact
> gap closed in `2d35a0a`.
>
> **Suggestion:** call the existing `ai_helper.py guard` subcommand before the
> `bash -c`, as `run_linux_agent` does at `ai:730`, and add a regression test
> asserting the command is blocked.

Compare the unhelpful version: "this looks unsafe". The author cannot act on that.

**On praise:** say it when it is true, and say *why*. "Nice — the de-obfuscation
pass runs before matching, so the matcher cannot be fooled by quote splicing"
teaches more than "LGTM".

---

## 7. What is automated, so humans don't have to check it

Already enforced by CI (`.github/workflows/ci.yml`):

- `bash -n` on every shell script
- `python -m py_compile *.py`
- `pyflakes *.py tests/*.py` — undefined names, unused imports
- pytest on 3.10 / 3.11 / 3.12
- wheel contains the 7 bundled skills
- no tracked build artefacts

Added alongside this document (`scripts/review_gate.py`, wired into CI):

- function-length budget (§3.4) with an explicit allow-list that may only shrink
- no new `shell=True` / `eval` / `exec` call site outside the allow-list
- every safety module still has its regression tests present
- no obvious secret literals committed

Everything else in §3 is the reviewer's job. If you find yourself checking
something mechanical for the third time, propose a gate for it instead.

---

## 8. Reviewing this process

The process is code. If a rule is consistently ignored, that is evidence the rule
is wrong — change it in a PR against this file rather than quietly not following
it. Rules that everyone works around are worse than no rules, because they teach
that the documented standard is optional.
