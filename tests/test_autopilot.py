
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
