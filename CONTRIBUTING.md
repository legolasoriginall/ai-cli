# Contributing to ai-cli

Thanks for working on this. The short version: make a small branch, write a test
for the behaviour you change, open a PR, and read
[CODE_REVIEW.md](CODE_REVIEW.md) so you know what the reviewer will ask.

---

## Local setup

```sh
git clone https://github.com/legolasoriginall/ai-cli.git
cd ai-cli

# The core is pure Python; installing it must not drag in torch.
python3 -m pip install --no-deps -e .
python3 -m pip install pytest pyflakes pre-commit
pre-commit install

make test        # shell syntax + byte-compile + pytest
```

`torch` and `transformers` are optional and imported lazily. Do not add them to
your dev environment to run the tests — if a test needs them, the test is wrong.

```sh
python3 -m pytest -q tests           # the full suite, ~12s
python3 -m pytest -q tests/test_security.py -v
python3 -m pyflakes *.py tests/*.py
bash -n ai && bash -n install.sh
pre-commit run --all-files            # same checks as CI lint job
```

All four must pass before you open a PR. They are the same checks CI runs.

---

## Before you start

**Is this a security-relevant change?** If you are touching the command matcher,
path permissions, secret handling, server auth, or `install.sh`, read
[SECURITY.md](SECURITY.md) first and say so in the PR. Those files have a
security reviewer requirement (CODE_REVIEW.md §4.4).

**Is it bigger than 400 lines?** Consider splitting. If it genuinely cannot be
split, explain why in the description — a reviewer who understands the shape of a
large change reviews it better than one who is annoyed by it.

---

## Workflow

```sh
git switch -c fix/describe-the-thing main
# ... change, test ...
git add -A
git commit            # see message format below
git push -u origin fix/describe-the-thing
gh pr create --fill   # then fill in the template properly
```

### Branch names

`<type>/<slug>` — `fix/installer-agent-safety`, `security/command-gate`,
`docs/review-standards`.

### Commit messages

```
fix(skills): never report the ai launcher as a missing binary

`env -i PATH=/usr/bin:/bin` made `ai` invisible to the constraint check, so
every skill reported a missing binary and `ai skills match` refused to run.
Check for the launcher explicitly instead of relying on PATH.
```

- Imperative subject, lower case, no trailing full stop, ~72 chars.
- Blank line, then a body that explains **why** — the diff already shows *what*.
- Types: `feat`, `fix`, `security`, `test`, `docs`, `ci`, `refactor`, `perf`,
  `build`, `chore`. `security:` always gets a security reviewer.

One logical change per commit. If you find yourself writing "and also", that is
two commits.

---

## Writing tests

Tests live in `tests/` and are named for the behaviour, not the function:

```python
def test_dangerous_commands_are_flagged(command, reason):
    """A wrapper token must not hide the real command from the matcher."""
    assert dangerous_reason(command) == reason
```

Rules:

- **No network, no model, no torch.** CI has none of them.
- **Bug fix ⇒ a test that fails before your fix.** Confirm it fails, then fix.
  Say so in the PR.
- **Assert behaviour, not internals.** Prefer the exit code, stdout, or return
  value over a private attribute.
- **For the command matcher, try to defeat your own fix.** The most valuable
  tests in this repo are the ones written *after* a fix, attacking it. Six
  bypasses survived the first version of the matcher and were only found that way.

Run just what you touched:

```sh
python3 -m pytest -q tests/test_security.py -k dangerous -v
```

---

## Definition of done

Your PR is ready to merge when:

1. CI is green (`lint`, `test` on 3.10/3.11/3.12, `smoke`, `package`).
2. Every new behaviour has a test, or you explained why it cannot have one.
3. No open 🔴 or unresolved 🟡 from review.
4. `CHANGELOG.md` has an entry under `[Unreleased]` if users would notice.
5. The description matches what the code does.

See CODE_REVIEW.md §4.5.

---

## Things that will get a PR rejected

- A new `shell=True` / `bash -c` / `eval` / `exec` on model output that does not
  go through the guard. This is the one thing we do not compromise on.
- A test that requires the network or a downloaded model.
- A behaviour change with no test.
- Dropping Python 3.10 support without a decision recorded in the PR.
- A traceback shown to the user instead of a clean error message.
- Reformatting files you did not otherwise change (it hides the real diff).

---

## Where things are

| Path | What |
|---|---|
| `ai` | The bash launcher and the agent loops |
| `autopilot.py` | `ai auto`: the step loop, command matcher, checkpoints |
| `permissions.py` | Path grants and the static command check |
| `redaction.py` | Secret masking and private-file writes |
| `server_auth.py` | Bearer token + loopback Host check for the model server |
| `audit.py` | The command audit trail |
| `skills/` | Bundled playbooks (data, not a package) |
| `tests/` | The suite; `test_security.py` pins every known bypass |
| `SECURITY.md` | Threat model and the findings behind the current design |
| `CODE_REVIEW.md` | **The review standard** |

---

## Changing the review process

`CODE_REVIEW.md` is reviewed like code. If a rule is consistently not followed,
that is evidence the rule is wrong — open a PR against it rather than quietly
working around it.
