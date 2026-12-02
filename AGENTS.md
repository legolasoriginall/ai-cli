# Repository instructions for AI agents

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
