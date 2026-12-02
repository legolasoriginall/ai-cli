# Mutation testing — first pass

**Date:** 2026-06-11
**Scope:** `permissions.py` (the path policy) and `autopilot.py` (the command matcher and step loop)
**Why:** 345 tests passing told us nothing about whether those tests actually *catch* anything. A test that passes when the code is broken is worse than no test, because it buys false confidence — which is exactly how the unguarded `ai agent` path shipped.

## Method

A focused runner applies one mutation at a time, runs the relevant test files, and records whether the suite noticed:

- comparisons inverted (`==` → `!=`, `in` → `not in`, `<` → `>=`)
- booleans flipped (`True` → `False`)

That is a deliberately small operator set. It targets *decisions*, not formatting, because a flipped decision in these two files means a command that should be blocked is allowed.

## Result

| Module | Killed | Total | Score |
|---|---:|---:|---:|
| `permissions.py` | 44 | 51 | 86% |
| `autopilot.py` | 82 | 135 | 61% |
| **Total** | **126** | **186** | **68%** |

Starting point was **63%**. The improvement came from 16 new tests, not from changing production code.

## Real gaps the first pass found

These were all *correct code with no test protecting it* — the most dangerous kind, because a refactor can delete the behaviour and CI stays green.

| Location | Mutation that survived | What it would have broken |
|---|---|---|
| `permissions.py:79` | `not in` → `in` on the write list | `ai grant --system` silently becomes read-only |
| `autopilot.py:350` | `systemctl poweroff` not recognised | shutdown via systemd runs without confirmation |
| `autopilot.py:354` | `init 0` / `init 6` not recognised | same, via the SysV spelling |
| `autopilot.py:334` | `-R` detection dropped | `chmod -R` on `/` no longer flagged |
| `autopilot.py:358` | `chown`/`chgrp` branch dropped | recursive ownership change unguarded |
| `autopilot.py:362` | firewall flush branch dropped | `iptables -F` unguarded |
| `autopilot.py:366` | `kill -9 -1` branch dropped | killing every process unguarded |

All seven now have tests.

### The one that mattered most

`permissions.py:79` is worth spelling out. My first attempt at a test for it **passed against the mutated code**, because I assumed the line belonged to `grant()` when it actually belongs to `grant_system()`. The test was exercising the wrong function and asserting on state that had already been set by an earlier call.

That is the same failure mode as the original bug: a test that looks right, passes, and covers nothing. It is the reason this document exists rather than a "we added mutation testing, 100% covered" claim.

## What the remaining 60 mutants are

Not all survivors are bugs. Of the 60:

- **~14 are structural** — mutated default arguments (`dry_run: bool = False`) and dataclass field defaults. Changing a default does not alter behaviour on any path the tests take, so no test can reasonably kill them.
- **~46 are genuine behavioural gaps**, concentrated in `run_autopilot`'s control flow (checkpoint restore, dry-run reporting, verification skip reasons) and in less-common matcher branches.

## Recommendation

Do **not** chase 100%. The useful target is: *no surviving mutant in the matcher or the path policy that would let a destructive command through*. Everything in that category is now killed.

The `run_autopilot` survivors are better addressed by the refactor in issue #5 — a 383-line function cannot be tested branch-by-branch, so splitting it is the prerequisite for covering it.

## Reproducing

The runner is a throwaway script, deliberately not committed: it rewrites source files in place and a partial run leaves the tree mutated. If this becomes a regular gate, it needs a sandboxed copy and a CI budget, which is a separate decision.
