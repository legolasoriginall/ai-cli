"""One-shot and recurring scheduled tasks for the coding agent.

Inspired by AlphaCode's ``schedule`` command. Jobs are stored as JSON in
``~/.ai-cli/schedule.json`` (override with ``AI_SCHEDULE_FILE``). Each job has
its own fresh session. A single overdue occurrence catches up after downtime
and the original interval then resumes.

The store is append-safe: an occurrence is recorded *before* it runs, so a
crash mid-run can skip a job rather than repeat its side effects.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict, cast

STORE = Path(os.environ.get("AI_SCHEDULE_FILE",
                            os.path.expanduser("~/.ai-cli/schedule.json")))

JOB_STATUSES = ("pending", "paused", "done", "cancelled")
MIN_INTERVAL_SECONDS = 60  # recurring jobs fire at most once per minute


class Job(TypedDict):
    id: str
    prompt: str
    kind: str
    status: str
    next_run: float
    interval: int | None
    cwd: str
    created_at: float
    last_run: float | None
    runs: int


def _load() -> list[Job]:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return cast(list[Job], data.get("jobs", [])) if isinstance(data, dict) else []


def _save(jobs: list[Job]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(STORE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps({"version": 1, "jobs": jobs},
                                ensure_ascii=False, indent=2).encode("utf-8"))
    finally:
        os.close(fd)


def parse_at(value: str) -> float:
    """Parse an RFC3339 timestamp (or ISO date) into epoch seconds."""
    text = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def create(
    prompt: str,
    *,
    in_minutes: float | None = None,
    every_minutes: float | None = None,
    at: str = "",
    prompt_file: str = "",
    cwd: str = "",
    now: float | None = None,
) -> Job:
    """Create a one-shot or recurring job. Mutually exclusive time options."""
    prompt = prompt.strip()
    if prompt_file and not prompt:
        prompt = Path(prompt_file).read_text(encoding="utf-8").strip()
    if not prompt:
        raise ValueError("a prompt (or --prompt-file) is required")
    given = sum(bool(x) for x in (in_minutes, every_minutes, at))
    if given > 1:
        raise ValueError("use only one of --in-minutes, --every-minutes, --at")
    current = time.time() if now is None else now
    if at:
        first = parse_at(at)
    elif in_minutes is not None:
        first = current + in_minutes * 60
    elif every_minutes is not None:
        first = current + max(MIN_INTERVAL_SECONDS, every_minutes * 60)
    else:
        first = current  # one-shot, run on next due tick
    interval = None
    if every_minutes is not None:
        interval = max(MIN_INTERVAL_SECONDS, int(every_minutes * 60))
    job: Job = {
        "id": uuid.uuid4().hex[:12],
        "prompt": prompt,
        "kind": "recurring" if interval else "once",
        "status": "pending",
        "next_run": first,
        "interval": interval,
        "cwd": cwd or os.getcwd(),
        "created_at": current,
        "last_run": None,
        "runs": 0,
    }
    jobs = _load()
    jobs.append(job)
    _save(jobs)
    return job


def list_jobs() -> list[Job]:
    return sorted(_load(), key=lambda j: j.get("next_run", 0))


def _mutate(job_id: str, change: Callable[[Job], object]) -> bool:
    jobs = _load()
    for job in jobs:
        if job["id"].startswith(job_id):
            change(job)
            _save(jobs)
            return True
    return False


def pause(job_id: str) -> bool:
    return _mutate(job_id, lambda j: cast(dict[str, object], j).update(status="paused")
                   if j["status"] == "pending" else None)


def resume(job_id: str) -> bool:
    def change(job: Job) -> None:
        if job["status"] == "paused":
            job["status"] = "pending"
            job["next_run"] = max(job["next_run"], time.time())
    return _mutate(job_id, change)


def cancel(job_id: str) -> bool:
    return _mutate(job_id, lambda j: cast(dict[str, object], j).update(status="cancelled"))


def due_jobs(now: float | None = None) -> list[Job]:
    current = time.time() if now is None else now
    return [j for j in _load()
            if j["status"] == "pending" and j["next_run"] <= current]


def record_run(job_id: str, now: float | None = None) -> bool:
    """Mark an occurrence as started and advance to the next run time.

    For recurring jobs, missed occurrences after downtime are skipped: the
    next run is the first interval strictly after ``now``.
    """
    current = time.time() if now is None else now

    def change(job: Job) -> None:
        job["runs"] += 1
        job["last_run"] = current
        if job.get("interval"):
            nxt = job["next_run"] + cast(int, job["interval"])
            while nxt <= current:
                nxt += cast(int, job["interval"])
            job["next_run"] = nxt
        else:
            job["status"] = "done"

    return _mutate(job_id, change)


def format_job(job: Job) -> str:
    when = datetime.fromtimestamp(job["next_run"], tz=timezone.utc).isoformat()
    return (f"{job['id']}  [{job['status']}/{job['kind']}]  next {when}  "
            f"runs {job['runs']}  {job['prompt'][:60]}")
