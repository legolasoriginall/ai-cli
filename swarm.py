"""Swarm mode for ai-cli — parallel sub-agents for complex tasks.

Inspired by AlphaCode's swarm: a planner decomposes a goal into independent
subtasks, each is executed by a separate agent (using free OpenCode models or
the local model), then results are merged into a final answer.

Runs on a phone because subtasks use fast cloud models by default.
"""

import concurrent.futures
import json
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

PLANNER_SYSTEM = (
    "You are a task planner. Split the user's goal into at most N independent "
    "subtasks. Output ONLY a JSON array of strings, each a self-contained task. "
    "No markdown, no explanation."
)


@dataclass
class SwarmResult:
    task: str
    answer: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.answer) and not self.error


def parse_plan(text: str, max_tasks: int = 4) -> list[str]:
    """Extract a JSON array of subtasks from planner output."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        text = text.removeprefix("json")
    try:
        data = json.loads(text)
    except ValueError:
        # Fallback: one subtask per non-empty line.
        data = [line.strip("-* ") for line in text.splitlines() if line.strip()]
    if not isinstance(data, list):
        data = [str(data)]
    return [str(item).strip() for item in data if str(item).strip()][:max_tasks]


def run_swarm(
    task: str,
    generate: Callable[[str], str],
    max_tasks: int = 4,
    workers: int = 4,
) -> dict[str, Any]:
    """Plan, execute subtasks in parallel, and return structured results."""
    plan_prompt = (
        f"{PLANNER_SYSTEM}\n\nN={max_tasks}\nGoal: {task}\n"
        "Return a JSON array of subtask strings:"
    )
    try:
        raw_plan = generate(plan_prompt)
    except Exception as exc:  # noqa: BLE001
        return {"task": task, "tasks": [], "error": f"planning failed: {exc}"}

    tasks = parse_plan(raw_plan, max_tasks)
    if not tasks:
        return {"task": task, "tasks": [], "error": "planner returned no subtasks"}

    results: list[SwarmResult] = []

    def worker(subtask: str) -> SwarmResult:
        try:
            answer = generate(subtask)
            return SwarmResult(task=subtask, answer=answer.strip())
        except Exception as exc:  # noqa: BLE001
            return SwarmResult(task=subtask, error=str(exc))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(worker, t) for t in tasks]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())

    # Keep the planner's original ordering.
    order = {t: i for i, t in enumerate(tasks)}
    results.sort(key=lambda r: order.get(r.task, 999))

    # Merge cloud results; if planning failed, try the local engine as fallback.
    successes = [r for r in results if r.ok]
    if successes:
        return {
            "task": task,
            "tasks": [asdict(r) for r in results],
            "summary": format_summary(results),
        }

    # Cloud unavailable (e.g. free usage limit) — retry with local model.
    try:
        from ai_engine import batch_generate
        local: Callable[[str], str] = lambda p: batch_generate(
            "Qwen/Qwen2.5-0.5B-Instruct", p, 80, 0.8, 0.95
        )
        raw_plan = local(plan_prompt)
    except Exception as exc:  # noqa: BLE001
        return {"task": task, "tasks": [], "error": f"all models failed: {exc}"}

    tasks = parse_plan(raw_plan, max_tasks)
    if not tasks:
        return {"task": task, "tasks": [], "error": "planner returned no subtasks"}
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, 2)) as pool:
        futures = [pool.submit(worker, t) for t in tasks]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
    order = {t: i for i, t in enumerate(tasks)}
    results.sort(key=lambda r: order.get(r.task, 999))
    return {
        "task": task,
        "tasks": [asdict(r) for r in results],
        "summary": format_summary(results),
        "backend": "local-fallback",
    }


def format_summary(results: list[SwarmResult]) -> str:
    lines = ["Swarm result:"]
    for i, r in enumerate(results, 1):
        status = "OK" if r.ok else "FAILED"
        lines.append(f"\n[{i}] {status} — {r.task}")
        lines.append(r.answer or f"error: {r.error}")
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: swarm.py <task>", file=sys.stderr)
        return 2
    from opencode_provider import generate as oc_generate
    result = run_swarm(sys.argv[1], lambda p: oc_generate(p))
    print(result.get("error") or result.get("summary", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
