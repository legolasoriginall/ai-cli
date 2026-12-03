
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
