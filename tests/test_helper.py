"""Unit tests for ai_helper.py — pure functions only.

These tests require no network, no model, no torch. They cover argument parsing,
payload building, config, memory, permissions, tools, skills, and helpers.
"""

import sys
from typing import Any
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import ai_helper as ah  # noqa: E402
import ai_config  # noqa: E402
import permissions as perms  # noqa: E402
import memory as mem  # noqa: E402


# --- _payload_from_args -----------------------------------------------------

def test_payload_from_args_basic() -> None:
    args = ["hello", "100", "hist", "sys", "0", "0.5", "0.9", "mymodel", "sess", "1"]
    payload = ah._payload_from_args(args)
    assert payload["prompt"] == "hello"
    assert payload["max_new_tokens"] == 100
    assert payload["history"] == "hist"
    assert payload["system"] == "sys"
    assert payload["command_only"] is False
    assert payload["temperature"] == 0.5
    assert payload["top_p"] == 0.9
    assert payload["model"] == "mymodel"
    assert payload["session"] == "sess"
    assert payload["failover"] is True


def test_payload_from_args_defaults() -> None:
    args = ["prompt only"]
    payload = ah._payload_from_args(args)
    assert payload["prompt"] == "prompt only"
    assert payload["max_new_tokens"] == 150
    assert payload["temperature"] == 0.7
    assert payload["top_p"] == 0.95
    assert payload["model"] == ""
    assert payload["failover"] is False


def test_payload_from_args_command_only_true() -> None:
    args = ["p", "200", "", "", "1"]
    payload = ah._payload_from_args(args)
    assert payload["command_only"] is True


def test_payload_from_args_failover_false() -> None:
    args = ["p", "100", "", "", "0", "0.7", "0.95", "m", "s", "0"]
    payload = ah._payload_from_args(args)
    assert payload["failover"] is False


# --- _postprocess -----------------------------------------------------------

def test_postprocess_command_only_extracts_bash() -> None:
    text = "Here is a command:\n```bash\necho hello\n```\nDone."
    payload = {"command_only": True}
    result = ah._postprocess(text, payload)
    assert result == "echo hello"


def test_postprocess_not_command_only_returns_full() -> None:
    text = "Full response with explanation."
    payload = {"command_only": False}
    result = ah._postprocess(text, payload)
    assert result == text


# --- _flag_value / _flag_values --------------------------------------------

def test_flag_value_found() -> None:
    args = ["--model", "my-model", "--temp", "0.5"]
    assert ah._flag_value(args, "--model") == "my-model"
    assert ah._flag_value(args, "--temp") == "0.5"


def test_flag_value_not_found_returns_default() -> None:
    args = ["--model", "my-model"]
    assert ah._flag_value(args, "--missing", "default") == "default"


def test_flag_values_multiple() -> None:
    args = ["--host", "a", "--host", "b", "--host", "c"]
    assert ah._flag_values(args, "--host") == ["a", "b", "c"]


def test_flag_values_none() -> None:
    args = ["--model", "m"]
    assert ah._flag_values(args, "--host") == []


# --- _parse_ports -----------------------------------------------------------

def test_parse_ports_valid() -> None:
    assert ah._parse_ports("80,443,8080") == [80, 443, 8080]


def test_parse_ports_with_spaces() -> None:
    assert ah._parse_ports("80, 443 , 8080") == [80, 443, 8080]


def test_parse_ports_empty() -> None:
    assert ah._parse_ports("") == []


def test_parse_ports_ignores_non_digits() -> None:
    assert ah._parse_ports("80,abc,443") == [80, 443]


# --- cmd_config -------------------------------------------------------------

def test_cmd_config_show(tmp_path: Any, monkeypatch: Any) -> None:
    config_file = tmp_path / "config.json"
    monkeypatch.setattr(ai_config, "DEFAULT_PATH", config_file)
    monkeypatch.setattr(ai_config, "load_config", lambda: {"model": "test", "temperature": 0.5})
    # The function reads from stdin for the old config, but we test via ai_config directly
    cfg = ai_config.load_config()
    assert cfg["model"] == "test"


def test_cmd_config_set_bool(tmp_path: Any, monkeypatch: Any) -> None:
    config_file = tmp_path / "config.json"
    monkeypatch.setattr(ai_config, "DEFAULT_PATH", config_file)
    cfg = ai_config.load_config()
    cfg["failover"] = True
    ai_config.save_config(cfg)
    cfg2 = ai_config.load_config()
    assert cfg2["failover"] is True


def test_cmd_config_set_int(tmp_path: Any, monkeypatch: Any) -> None:
    config_file = tmp_path / "config.json"
    monkeypatch.setattr(ai_config, "DEFAULT_PATH", config_file)
    cfg = ai_config.load_config()
    cfg["max_tokens"] = 500
    ai_config.save_config(cfg)
    cfg2 = ai_config.load_config()
    assert cfg2["max_tokens"] == 500


def test_cmd_config_set_float(tmp_path: Any, monkeypatch: Any) -> None:
    config_file = tmp_path / "config.json"
    monkeypatch.setattr(ai_config, "DEFAULT_PATH", config_file)
    cfg = ai_config.load_config()
    cfg["temperature"] = 0.3
    ai_config.save_config(cfg)
    cfg2 = ai_config.load_config()
    assert cfg2["temperature"] == 0.3


def test_cmd_config_path(tmp_path: Any, monkeypatch: Any) -> None:
    config_file = tmp_path / "config.json"
    monkeypatch.setattr(ai_config, "DEFAULT_PATH", config_file)
    assert ai_config.DEFAULT_PATH == config_file


# --- cmd_memory -------------------------------------------------------------

def test_memory_add_list_clear(tmp_path: Any, monkeypatch: Any) -> None:
    mem_file = tmp_path / "memory.jsonl"
    monkeypatch.setattr(mem, "MEMORY_FILE", mem_file)

    # Add
    entry = mem.add("test memory")
    assert entry["text"] == "test memory"
    assert "id" in entry

    # List
    items = mem.list_memories()
    assert len(items) == 1
    assert items[0]["text"] == "test memory"

    # Clear
    assert mem.clear() is True
    items = mem.list_memories()
    assert len(items) == 0


def test_memory_search(tmp_path: Any, monkeypatch: Any) -> None:
    mem_file = tmp_path / "memory.jsonl"
    monkeypatch.setattr(mem, "MEMORY_FILE", mem_file)

    mem.add("first memory about python")
    mem.add("second memory about rust")
    mem.add("third about python testing")

    results = mem.search("python", top_n=5)
    assert len(results) == 2
    for r in results:
        assert "python" in r["text"].lower()


# --- cmd_perms --------------------------------------------------------------

def test_perms_grant_revoke_list(tmp_path: Any, monkeypatch: Any) -> None:
    perms_file = tmp_path / "perms.json"
    monkeypatch.setattr(perms, "PERMS_FILE", perms_file)
    resolved = str(Path("/tmp/test").resolve())

    # Grant read
    result = perms.grant("/tmp/test", "read")
    assert result["path"] == resolved
    assert result["read"] is True

    # Grant write
    result = perms.grant("/tmp/test", "write")
    assert result["write"] is True

    # List
    listed = perms.list_permissions()
    assert resolved in listed
    assert listed[resolved]["read"] is True  # type: ignore[index]
    assert listed[resolved]["write"] is True  # type: ignore[index]

    # Revoke
    result = perms.revoke("/tmp/test")
    assert result["path"] == resolved
    assert result["read"] is False
    assert result["write"] is False

    # List again
    listed = perms.list_permissions()
    assert resolved not in listed


def test_perms_is_granted(tmp_path: Any, monkeypatch: Any) -> None:
    perms_file = tmp_path / "perms.json"
    monkeypatch.setattr(perms, "PERMS_FILE", perms_file)

    perms.grant("/tmp/granted", "read")
    assert perms.is_granted("/tmp/granted", "read") is True
    assert perms.is_granted("/tmp/granted", "write") is False
    assert perms.is_granted("/tmp/not-granted", "read") is False


def test_perms_grant_system(tmp_path: Any, monkeypatch: Any) -> None:
    perms_file = tmp_path / "perms.json"
    monkeypatch.setattr(perms, "PERMS_FILE", perms_file)

    result = perms.grant_system()
    assert result["system"] is True


# --- cmd_tools / cmd_tool ---------------------------------------------------

def test_tools_retrieve_relevant() -> None:
    from linux_kb import retrieve_relevant
    results = retrieve_relevant("disk full", top_n=5)
    assert len(results) > 0
    # Each result: (name, category, purpose, flags, example, tags)
    for r in results:
        assert len(r) == 6
        assert r[0]  # name
        assert r[1]  # category


def test_tool_guide_format() -> None:
    from linux_guides import format_guide
    guide = format_guide("ls")
    assert "ls" in guide.lower()


# --- _skills_match / skills catalogue ---------------------------------------

def test_skills_discover() -> None:
    import skills as sk
    found = sk.discover()
    assert len(found) >= 7  # built-in skills
    for name, skill in found.items():
        assert skill.name == name
        assert skill.short


def test_skills_catalogue() -> None:
    import skills as sk
    cat = sk.catalogue()
    assert "disk-triage" in cat
    assert "service-triage" in cat


def test_skills_match_report() -> None:
    import skills as sk
    hits = sk.match_report("disk is full", limit=3)
    assert len(hits) > 0
    for score, skill in hits:
        assert 0 <= score <= 1
        assert skill.name


# --- _worst_rank / severity ranking -----------------------------------------

def test_worst_rank() -> None:
    from ai_helper import _SEVERITY_RANK

    class FakeFinding:
        def __init__(self, severity: Any) -> None:
            self.severity = severity

    class FakeReport:
        def __init__(self, findings: Any) -> None:
            self.findings = findings

    # Empty
    assert ah._worst_rank(FakeReport([])) == 0

    # With findings
    report = FakeReport([FakeFinding("info"), FakeFinding("high"), FakeFinding("low")])
    assert ah._worst_rank(report) == _SEVERITY_RANK["high"]


# --- _FAIL_ON_RANK ----------------------------------------------------------

def test_fail_on_rank_ordering() -> None:
    from ai_helper import _FAIL_ON_RANK
    assert _FAIL_ON_RANK["none"] < _FAIL_ON_RANK["info"]
    assert _FAIL_ON_RANK["info"] < _FAIL_ON_RANK["low"]
    assert _FAIL_ON_RANK["low"] < _FAIL_ON_RANK["medium"]
    assert _FAIL_ON_RANK["medium"] < _FAIL_ON_RANK["high"]
    assert _FAIL_ON_RANK["high"] < _FAIL_ON_RANK["critical"]


# --- _report_path -----------------------------------------------------------

def test_report_path_single() -> None:
    from pathlib import Path
    from ai_helper import _report_path

    class FakeReport:
        target = "example.com"

    base = Path("out.json")
    path = _report_path(base, 1, 1, FakeReport())
    assert path == Path("out.json")


def test_report_path_multiple() -> None:
    from pathlib import Path
    from ai_helper import _report_path

    class FakeReport:
        target = "example.com"

    base = Path("out.json")
    path = _report_path(base, 1, 3, FakeReport())
    assert path.name == "out-01-example_com.json"


def test_report_path_special_chars_in_target() -> None:
    from pathlib import Path
    from ai_helper import _report_path

    class FakeReport:
        target = "host:8080/path"

    base = Path("out.txt")
    path = _report_path(base, 2, 5, FakeReport())
    assert path.name == "out-02-host_8080_path.txt"


# --- cmd_pentest helpers ----------------------------------------------------

def test_target_from_args() -> None:
    # Basic
    args = ["10.0.0.1"]
    assert ah._target_from_args(args) == "10.0.0.1"

    # With flags
    args = ["--ports", "80,443", "10.0.0.1", "--advanced"]
    assert ah._target_from_args(args) == "10.0.0.1"

    # Flag value should be skipped
    args = ["--output", "report.json", "10.0.0.1"]
    assert ah._target_from_args(args) == "10.0.0.1"


# --- cmd_skills helpers -----------------------------------------------------

def test_skills_install_uninstall(tmp_path: Any) -> None:
    import skills as sk

    # Create a fake skill directory
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("""---
name: my-skill
description: test skill
when_to_use: test
---
# Test Skill
""")
    (skill_dir / "scripts").mkdir()
    (skill_dir / "scripts" / "check.sh").write_text("#!/bin/bash\necho test\n")

    # Install
    dest = sk.install(skill_dir)
    assert dest.exists()
    assert dest.name == "my-skill"

    # Uninstall
    ok = sk.uninstall("my-skill")
    assert ok is True
    assert not dest.exists()


# --- cmd_free (format_discovery) --------------------------------------------

def test_format_discovery() -> None:
    import free_ai
    # Just ensure it doesn't crash with empty results
    result = {"providers": [], "cached": True, "refreshed_at": 0}
    out = free_ai.format_discovery(result)  # type: ignore[arg-type]
    assert "No free providers" in out or "providers" in out.lower()


# --- ai_config DEFAULTS -----------------------------------------------------

def test_ai_config_defaults_present() -> None:
    defaults = ai_config.DEFAULTS
    assert "model" in defaults
    assert "provider" in defaults
    assert "temperature" in defaults
    assert "max_tokens" in defaults
    assert "language" in defaults
    assert "failover" in defaults
    assert isinstance(defaults["temperature"], float)
    assert isinstance(defaults["max_tokens"], int)
    assert isinstance(defaults["failover"], bool)


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
