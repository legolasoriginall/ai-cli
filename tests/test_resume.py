from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

import autopilot as ap
import recover_advanced as ra


def test_checkpoint_saved_before_action_and_shell_phase(
    tmp_path: Path, monkeypatch: Any
) -> None:
    ckpt = tmp_path / "checkpoint.json"
    phases: list[str] = []
    original_checkpoint = ra.checkpoint

    def recording_checkpoint(
        state: dict[str, Any],
        name: str = "autopilot",
        checkpoint_file: str | os.PathLike[str] | None = None,
    ) -> dict[str, Any]:
        phases.append(state["last_phase"])
        return original_checkpoint(state, name=name, checkpoint_file=checkpoint_file)

    monkeypatch.setattr(ra, "checkpoint", recording_checkpoint)

    def gen(prompt: str, system: str = "") -> str:
        return "```bash\ntrue\n```"

    result = ap.run_autopilot("test", gen, max_steps=1, checkpoint_file=ckpt)
    assert result.done is False
    assert "PRECHECK" in phases
    assert "ALLOW" in phases
    assert "shell" in phases
    state = ra.load_checkpoint(name="autopilot", checkpoint_file=ckpt)
    assert state is not None
    assert state["next_step"] == 2
    assert state["max_steps"] == 1
    assert state["last_phase"] == "shell"
    assert state["steps"][0]["command"] == "true"


def test_done_archives_checkpoint(tmp_path: Path) -> None:
    ckpt = tmp_path / "checkpoint.json"
    calls: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        # A bare TASK_COMPLETE is rejected as premature; run a step first.
        calls["n"] += 1
        return "```bash\ntrue\n```" if calls["n"] == 1 else "TASK_COMPLETE"

    result = ap.run_autopilot("done", gen, max_steps=4, checkpoint_file=ckpt)
    assert result.done is True
    assert not ckpt.exists()
    assert list(tmp_path.glob("checkpoint.done.*.json"))


def test_cancellation_archives_checkpoint(tmp_path: Path) -> None:
    ckpt = tmp_path / "checkpoint.json"

    def gen(prompt: str, system: str = "") -> str:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        ap.run_autopilot("cancel", gen, max_steps=2, checkpoint_file=ckpt)
    assert not ckpt.exists()
    assert list(tmp_path.glob("checkpoint.cancelled.*.json"))


def test_resume_from_last_step(tmp_path: Path) -> None:
    ckpt = tmp_path / "checkpoint.json"
    calls: list[str] = []

    def first(prompt: str, system: str = "") -> str:
        return "```bash\necho STEP_ONE\n```"

    result1 = ap.run_autopilot("resume me", first, max_steps=1, checkpoint_file=ckpt)
    assert len(result1.steps) == 1
    saved = ra.load_checkpoint(name="autopilot", checkpoint_file=ckpt)
    assert saved is not None
    assert saved["next_step"] == 2

    def second(prompt: str, system: str = "") -> str:
        calls.append(prompt)
        return "TASK_COMPLETE"

    result2 = ap.run_autopilot("", second, max_steps=12, checkpoint_file=ckpt, resume=True, extra_steps=3)
    assert result2.done is True
    assert len(result2.steps) == 1
    assert "[Step 1] $ echo STEP_ONE" in calls[0]


def test_tool_phase_and_checkpoint(tmp_path: Path, monkeypatch: Any) -> None:
    ckpt = tmp_path / "checkpoint.json"
    phases: list[str] = []
    original_checkpoint = ra.checkpoint

    def recording_checkpoint(
        state: dict[str, Any],
        name: str = "autopilot",
        checkpoint_file: str | os.PathLike[str] | None = None,
    ) -> dict[str, Any]:
        phases.append(state["last_phase"])
        return original_checkpoint(state, name=name, checkpoint_file=checkpoint_file)

    monkeypatch.setattr(ra, "checkpoint", recording_checkpoint)

    class FakeClient:
        def initialize(self) -> dict[str, Any]:
            return {}

        def call_tool(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
            return {"content": [{"type": "text", "text": "OK"}]}

    import mcp_client

    monkeypatch.setattr(mcp_client, "get_client", lambda server: FakeClient())
    calls: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        calls["n"] += 1
        return 'TOOL fake echo {}' if calls["n"] == 1 else "TASK_COMPLETE"

    result = ap.run_autopilot("tool", gen, max_steps=3, checkpoint_file=ckpt)
    assert result.done is True
    assert "TOOL" in phases
    assert "DONE" in phases


def test_plugin_phase_and_checkpoint(tmp_path: Path, monkeypatch: Any) -> None:
    ckpt = tmp_path / "checkpoint.json"
    phases: list[str] = []
    original_checkpoint = ra.checkpoint

    def recording_checkpoint(
        state: dict[str, Any],
        name: str = "autopilot",
        checkpoint_file: str | os.PathLike[str] | None = None,
    ) -> dict[str, Any]:
        phases.append(state["last_phase"])
        return original_checkpoint(state, name=name, checkpoint_file=checkpoint_file)

    monkeypatch.setattr(ra, "checkpoint", recording_checkpoint)
    import plugins

    monkeypatch.setattr(plugins, "run_plugin", lambda name, args: ("PLUGIN_OK", 0))
    calls: dict[str, int] = {"n": 0}

    def gen(prompt: str, system: str = "") -> str:
        calls["n"] += 1
        return "PLUGIN fake arg" if calls["n"] == 1 else "TASK_COMPLETE"

    result = ap.run_autopilot("plugin", gen, max_steps=3, checkpoint_file=ckpt)
    assert result.done is True
    assert "PLUGIN" in phases
