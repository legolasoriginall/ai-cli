from typing import Any

import rate_limit
import swarm


def test_parse_json_array() -> None:
    assert swarm.parse_plan('["a","b"]') == ["a", "b"]


def test_parse_fenced_json() -> None:
    assert swarm.parse_plan('```json\n["x","y"]\n```') == ["x", "y"]


def test_parse_markdown_list() -> None:
    assert swarm.parse_plan("- one\n- two") == ["one", "two"]


def test_parse_plain_text() -> None:
    assert swarm.parse_plan("plain task") == ["plain task"]


def test_parse_max_tasks() -> None:
    assert len(swarm.parse_plan('["a","b","c"]', max_tasks=2)) == 2


def test_format_summary() -> None:
    results = [
        swarm.SwarmResult(task="t1", answer="done"),
        swarm.SwarmResult(task="t2", error="failed"),
    ]
    text = swarm.format_summary(results)
    assert "[1] OK" in text
    assert "[2] FAILED" in text


def test_swarm_runs_in_parallel() -> None:
    def fake_generate(prompt: Any) -> Any:
        if "JSON array" in prompt:
            return '["task A","task B"]'
        return "answer: " + prompt
    result = swarm.run_swarm("goal", fake_generate, max_tasks=2, workers=2)
    assert len(result["tasks"]) == 2
    assert all(r["answer"] for r in result["tasks"])


def test_parse_retry_after() -> None:
    assert rate_limit.parse_retry_after('{"retryAfterMs":12345}') == 12345


def test_parse_retry_after_missing() -> None:
    assert rate_limit.parse_retry_after("no data") == 0
