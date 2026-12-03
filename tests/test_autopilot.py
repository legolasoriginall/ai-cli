
import autopilot as ap


def test_valid_command_real():
    assert ap.valid_command("uname -a") is True
    assert ap.valid_command("ls -la /tmp") is True
    assert ap.valid_command("grep -r foo .") is True


def test_valid_command_rejects_prose():
    assert ap.valid_command("Show me the output") is False
    assert ap.valid_command("please do this") is False
    assert ap.valid_command("") is False


def test_valid_command_rejects_questions():
    assert ap.valid_command("What is the kernel version?") is False


def test_run_command_success():
    out, code = ap.run_command("echo HELLO_AUTO", timeout=10)
    assert code == 0
    assert "HELLO_AUTO" in out


def test_run_command_failure():
    out, code = ap.run_command("false_command_xyz", timeout=10)
    assert code != 0
    assert out


def test_format_result():
    r = ap.AutoResult(goal="test")
    r.steps.append(ap.Step(1, command="echo hi", output="hi", ok=True))
    text = ap.format_result(r)
    assert "Autopilot: test" in text
    assert "[1] OK" in text


def test_autopilot_completes():
    calls = []

    def fake_generate(prompt, system=""):
        calls.append(prompt)
        if len(calls) == 1:
            return "```bash\necho AUTOSTEP\n```"
        return "TASK_COMPLETE"

    result = ap.run_autopilot("say hi", fake_generate, max_steps=5)
    assert result.done is True
    assert len(result.steps) == 1
    assert "AUTOSTEP" in result.steps[0].output


def test_autopilot_mcp_tool_call(monkeypatch):
    """Autopilot can call MCP tools (infinite tools) — TOOL server name args."""
    calls = {"n": 0}

    class FakeClient:
        def initialize(self):
            return {}

        def call_tool(self, name, args):
            return {"content": [{"type": "text", "text": "MCP_RESULT"}]}

    def fake_get_client(server):
        return FakeClient()

    import mcp_client
    monkeypatch.setattr(mcp_client, "get_client", fake_get_client)

    def gen(prompt, system=""):
        calls["n"] += 1
        if calls["n"] == 1:
            return 'TOOL fake echo {"text":"hi"}'
        return "TASK_COMPLETE"

    result = ap.run_autopilot("use tool", gen, max_steps=4)
    assert result.done is True
    assert any("MCP_RESULT" in s.output for s in result.steps)


def test_autopilot_respects_max_steps():
    def fake_generate(prompt, system=""):
        return "```bash\ntrue\n```"

    result = ap.run_autopilot("loop", fake_generate, max_steps=3)
    assert len(result.steps) == 3
    assert result.done is False


def test_autopilot_blocks_ungranted_paths(tmp_path, monkeypatch):
    """A path outside the user's grants must not be executed or deleted."""
    import json

    import audit
    import permissions

    perms = tmp_path / "permissions.json"
    perms.write_text(
        json.dumps({"read": [], "write": [str(tmp_path / "allowed")], "system": False}),
        encoding="utf-8",
    )
    monkeypatch.setattr(permissions, "PERMS_FILE", perms)
    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)

    target = tmp_path / "not-allowed" / "x"

    def gen(prompt, system=""):
        return f"```bash\nrm -rf {target}\n```"

    result = ap.run_autopilot(
        "blocked", gen, max_steps=1, checkpoint_file=tmp_path / "cp.json"
    )
    assert result.steps and result.steps[0].ok is False
    assert "not granted" in result.steps[0].output
    assert not target.exists()

    actions = [json.loads(line)["action"] for line in audit_log.read_text().splitlines()]
    assert "blocked" in actions


def test_autopilot_requires_confirmation_for_dangerous(tmp_path, monkeypatch):
    import audit
    import permissions

    monkeypatch.setattr(permissions, "PERMS_FILE", tmp_path / "missing-perms.json")
    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    asked = []

    def gen(prompt, system=""):
        return "```bash\nrm -rf /\n```"

    result = ap.run_autopilot(
        "danger",
        gen,
        max_steps=1,
        confirmer=lambda command, reason: asked.append(reason) or False,
        checkpoint_file=tmp_path / "cp.json",
    )
    assert asked, "dangerous command must ask for confirmation"
    assert result.steps[0].ok is False
    assert "not confirmed" in result.steps[0].output
    assert "blocked" in audit_log.read_text()


def test_autopilot_audits_executed_command(tmp_path, monkeypatch):
    import json

    import audit
    import permissions

    monkeypatch.setattr(permissions, "PERMS_FILE", tmp_path / "missing-perms.json")
    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)

    def gen(prompt, system=""):
        return "```bash\necho AUDIT_OK\n```"

    result = ap.run_autopilot(
        "audit", gen, max_steps=1, checkpoint_file=tmp_path / "cp.json"
    )
    assert result.steps[0].ok is True and "AUDIT_OK" in result.steps[0].output
    actions = [json.loads(line)["action"] for line in audit_log.read_text().splitlines()]
    assert "allow" in actions and "shell" in actions


# --- gate_details / violations_text helpers (dry-run path) ---

def test_gate_details_permissions_and_danger(tmp_path, monkeypatch):
    """_gate_details must report violations and danger in a single pass."""
    import json
    import permissions

    perms = tmp_path / "permissions.json"
    perms.write_text(
        json.dumps({"read": [], "write": [str(tmp_path / "allowed")], "system": False}),
        encoding="utf-8",
    )
    monkeypatch.setattr(permissions, "PERMS_FILE", perms)

    # Path under grant: no permission violation; not critical: no danger.
    allowed = str(tmp_path / "allowed")
    violations, danger = ap._gate_details(f"rm -rf {allowed}/x")
    assert violations == []
    assert danger is None

    # Ungranted path: violation reported.
    violations, danger = ap._gate_details("cat /etc/shadow")
    assert any(v["path"] == "/etc/shadow" and v["kind"] == "read" for v in violations)
    assert danger is None

    # Critical path with rm -rf: danger reported (even if granted via system).
    violations, danger = ap._gate_details("rm -rf /etc")
    assert danger == "recursive delete of a critical path"


def test_violations_text_formatting():
    """_violations_text must join path/kind pairs readably."""
    violations = [
        {"path": "/etc/shadow", "kind": "read"},
        {"path": "/tmp/allowed/x", "kind": "write"},
    ]
    text = ap._violations_text(violations)
    assert "/etc/shadow (read)" in text
    assert "/tmp/allowed/x (write)" in text
    assert ap._violations_text([]) == ""


# --- extracted per-step shell helpers ---

class _FakeSave:
    """Capture checkpoint calls for assertions."""

    def __init__(self):
        self.calls = []

    def __call__(self, phase, next_step, context_value, done=False, action="", output=""):
        self.calls.append(
            {
                "phase": phase,
                "next_step": next_step,
                "context": context_value,
                "done": done,
                "action": action,
                "output": output,
            }
        )


def test_blocked_step_records_audit_step_context_and_checkpoint(tmp_path, monkeypatch):
    """_blocked_step must audit, append a failed step, update context, and save."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)

    save = _FakeSave()
    messages = []
    result = ap.AutoResult(goal="test")
    context = "initial context"

    new_context = ap._blocked_step(
        "rm -rf /",
        "recursive delete of a critical path",
        "sess",
        1,
        "loop",
        result,
        context,
        save,
        messages.append,
        output_text="skipped: the same command already failed repeatedly",
    )

    assert new_context.startswith("initial context")
    assert "[Step 1] $ rm -rf /" in new_context
    assert "The command was not allowed: recursive delete of a critical path" in new_context
    assert len(result.steps) == 1
    assert result.steps[0].ok is False
    assert result.steps[0].output == "skipped: the same command already failed repeatedly"
    assert len(save.calls) == 1
    assert save.calls[0]["phase"] == "BLOCKED"
    assert save.calls[0]["action"] == "rm -rf /"
    assert audit_log.exists()
    lines = audit_log.read_text(encoding="utf-8").splitlines()
    assert any('"action": "blocked"' in line for line in lines)


def test_dry_run_shell_step_reports_without_executing(tmp_path, monkeypatch):
    """_dry_run_shell_step must not run the command; only record + checkpoint."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)

    # No permissions file -> check_command returns enforced=False, no violations.
    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")

    save = _FakeSave()
    messages = []
    result = ap.AutoResult(goal="test")
    context = "ctx"

    new_context, note = ap._dry_run_shell_step("echo hello", 1, result, context, save, messages.append, "sess")

    assert note == "would execute"
    assert len(result.steps) == 1
    assert result.steps[0].ok is True
    assert len(save.calls) == 1
    assert save.calls[0]["phase"] == "DRYRUN"
    assert "[dry-run] would execute; not executed" in result.steps[0].output


def test_run_and_audit_shell_executes_and_audits(tmp_path, monkeypatch):
    """_run_and_audit_shell must run the command and record shell audit."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")

    output, code = ap._run_and_audit_shell("echo HELLO_AUDIT", 10, "sess", 1)
    assert code == 0
    assert "HELLO_AUDIT" in output

    lines = audit_log.read_text(encoding="utf-8").splitlines()
    assert any('"action": "shell"' in line for line in lines)


def test_finalize_shell_step_appends_output_and_checkpoints(tmp_path, monkeypatch):
    """_finalize_shell_step must append output, truncate, and save."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)

    save = _FakeSave()
    messages = []
    result = ap.AutoResult(goal="test")
    context = "ctx"

    new_context = ap._finalize_shell_step(
        1, "echo hi", "hi output", 0, context, result, save, messages.append
    )

    assert "[Step 1] $ echo hi" in new_context
    assert "[Exit: 0]" in new_context
    assert "hi output" in new_context
    assert len(result.steps) == 1
    assert result.steps[0].ok is True
    assert len(save.calls) == 1
    assert save.calls[0]["phase"] == "shell"


# --- _run_shell_command end-to-end ---

def test_run_shell_command_dry_run_breaks(tmp_path, monkeypatch):
    """_run_shell_command with dry_run=True must return action='break' and not execute."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")

    save = _FakeSave()
    messages = []
    result = ap.AutoResult(goal="test")

    context, action = ap._run_shell_command(
        1, "echo hello", "ctx", result, save, messages.append, "sess",
        assume_yes=False, confirmer=None, dry_run=True, timeout=10,
    )

    assert action == "break"
    assert len(result.steps) == 1
    assert result.steps[0].ok is True


def test_run_shell_command_blocked_command_continues(tmp_path, monkeypatch):
    """_run_shell_command with a dangerous command must return action=None and block."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")

    save = _FakeSave()
    messages = []
    result = ap.AutoResult(goal="test")

    context, action = ap._run_shell_command(
        1, "rm -rf /", "ctx", result, save, messages.append, "sess",
        assume_yes=False, confirmer=lambda cmd, reason: False, dry_run=False, timeout=10,
    )

    assert action is None
    assert len(result.steps) == 1
    assert result.steps[0].ok is False
    assert "not confirmed" in result.steps[0].error or "not confirmed" in result.steps[0].output


def test_run_shell_command_allowed_executes(tmp_path, monkeypatch):
    """_run_shell_command with a safe command must execute and return action=None."""
    import audit

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")

    save = _FakeSave()
    messages = []
    result = ap.AutoResult(goal="test")

    context, action = ap._run_shell_command(
        1, "echo ALLOWED_OK", "ctx", result, save, messages.append, "sess",
        assume_yes=False, confirmer=None, dry_run=False, timeout=10,
    )

    assert action is None
    assert len(result.steps) == 1
    assert result.steps[0].ok is True
    assert "ALLOWED_OK" in result.steps[0].output
    assert "[Step 1] $ echo ALLOWED_OK" in context
    # Checkpoint phases: ALLOW then shell
    phases = [c["phase"] for c in save.calls]
    assert "ALLOW" in phases and "shell" in phases


def test_run_shell_command_self_heals_then_completes(tmp_path, monkeypatch):
    """A failed command triggers a self-heal fix; a successful fix breaks the streak."""
    import audit

    import selfheal

    audit_log = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_FILE", audit_log)
    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")

    calls = {"n": 0}

    def gen(prompt, system=""):
        calls["n"] += 1
        if calls["n"] == 1:
            return "```bash\ncat 'missing-file'\n```"
        return "TASK_COMPLETE"

    monkeypatch.setattr(
        selfheal,
        "heal",
        lambda command, error, context="": selfheal.HealResult(
            "echo HEALED_SELFHEAL", "healed via echo", 0.9, "not-found",
        ),
    )

    result = ap.run_autopilot(
        "heal me", gen, max_steps=6, checkpoint_file=tmp_path / "cp.json"
    )

    assert result.done is True
    healed = [s for s in result.steps if s.command == "echo HEALED_SELFHEAL"]
    assert healed, "the self-heal fix step must be recorded"
    assert healed[0].ok is True
    assert "HEALED_SELFHEAL" in healed[0].output
    failed = [s for s in result.steps if s.command and not s.ok]
    assert failed, "the original failing step must remain in the record"
    # The fix ran through the audit log under the selfheal session.
    lines = audit_log.read_text(encoding="utf-8").splitlines()
    assert any('"selfheal": true' in line for line in lines)


def test_run_shell_command_no_fix_known_still_stops(tmp_path, monkeypatch):
    """With no automated fix known, failures count toward the stop limit as before."""
    import selfheal

    monkeypatch.setattr(ap.permissions, "PERMS_FILE", tmp_path / "no-perms.json")
    monkeypatch.setattr(
        selfheal,
        "heal",
        lambda command, error, context="": selfheal.HealResult(None, "no fix known", 0.0, "unknown"),
    )

    def gen(prompt, system=""):
        return "```bash\nfalse\n```"

    result = ap.run_autopilot("keep failing", gen, max_steps=4, checkpoint_file=tmp_path / "cp.json")

    assert result.done is False
    assert result.stopped_reason == ""
    executed = [s for s in result.steps if s.command and not s.command.startswith(("verify:", "TASK_COMPLETE"))]
    assert len(executed) == 4
    assert all(not s.ok for s in executed)
    assert not any(s.command == "echo HEALED_SELFHEAL" for s in result.steps)
