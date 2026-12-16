"""Tests for one-shot and recurring scheduled tasks (`ai schedule`)."""
from typing import Any
from pathlib import Path

import time

import pytest

import schedule as sched


@pytest.fixture(autouse=True)
def isolated_store(tmp_path: Path, monkeypatch: Any) -> Any:
    monkeypatch.setattr(sched, "STORE", tmp_path / "schedule.json")
    return sched.STORE


def test_create_one_shot_and_list(tmp_path: Path) -> None:
    job = sched.create("Summarise the diff", cwd=str(tmp_path), now=1000.0)
    assert job["kind"] == "once" and job["status"] == "pending"
    assert job["next_run"] == 1000.0
    jobs = sched.list_jobs()
    assert len(jobs) == 1 and jobs[0]["id"] == job["id"]


def test_create_recurring_has_interval(tmp_path: Path) -> None:
    job = sched.create("Daily review", every_minutes=1440, now=1000.0)
    assert job["kind"] == "recurring"
    assert job["interval"] == 1440 * 60
    assert job["next_run"] == 1000.0 + 1440 * 60


def test_create_clamps_short_interval(tmp_path: Path) -> None:
    job = sched.create("Frequent", every_minutes=0.01, now=0.0)
    assert job["interval"] == sched.MIN_INTERVAL_SECONDS


def test_create_at_rfc3339(tmp_path: Path) -> None:
    job = sched.create("Do it", at="2030-01-01T00:00:00Z", now=0.0)
    expected = sched.parse_at("2030-01-01T00:00:00Z")
    assert job["next_run"] == expected


def test_create_prompt_from_file(tmp_path: Path) -> None:
    f = tmp_path / "prompt.md"
    f.write_text("  check the build  ", encoding="utf-8")
    job = sched.create("", prompt_file=str(f), now=0.0)
    assert job["prompt"] == "check the build"


def test_create_rejects_empty_prompt(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        sched.create("   ", now=0.0)


def test_create_rejects_conflicting_time_options(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        sched.create("x", in_minutes=5, every_minutes=5, now=0.0)


def test_due_jobs_only_pending_and_due(tmp_path: Path) -> None:
    sched.create("due now", in_minutes=0, now=0.0)
    sched.create("future", in_minutes=30, now=0.0)
    future = sched.list_jobs()[1]
    sched.pause(future["id"])
    due = sched.due_jobs(now=0.0)
    assert len(due) == 1 and due[0]["prompt"] == "due now"


def test_record_one_shot_marks_done(tmp_path: Path) -> None:
    job = sched.create("once", in_minutes=0, now=0.0)
    assert sched.record_run(job["id"], now=0.0)
    updated = sched.list_jobs()[0]
    assert updated["status"] == "done" and updated["runs"] == 1
    assert sched.due_jobs(now=999.0) == []


def test_record_recurring_advances_and_catches_up(tmp_path: Path) -> None:
    job = sched.create("daily", every_minutes=60, now=0.0)
    interval = float(job["interval"] or 0)
    # Downtime: now is 2.5 intervals later; one catch-up run, next interval resumes.
    assert sched.record_run(job["id"], now=interval * 2.5)
    updated = sched.list_jobs()[0]
    assert updated["status"] == "pending" and updated["runs"] == 1
    assert updated["next_run"] == interval * 3


def test_pause_resume_cancel(tmp_path: Path) -> None:
    job = sched.create("x", every_minutes=60, now=0.0)
    assert sched.pause(job["id"])
    assert sched.list_jobs()[0]["status"] == "paused"
    assert sched.due_jobs(now=time.time() + 99999) == []
    assert sched.resume(job["id"])
    assert sched.list_jobs()[0]["status"] == "pending"
    assert sched.cancel(job["id"])
    assert sched.list_jobs()[0]["status"] == "cancelled"


def test_partial_id_prefix_matches(tmp_path: Path) -> None:
    job = sched.create("x", every_minutes=60, now=0.0)
    assert sched.pause(job["id"][:4])
    assert sched.list_jobs()[0]["status"] == "paused"


def test_unknown_job_returns_false(tmp_path: Path) -> None:
    assert sched.pause("nope") is False
    assert sched.record_run("nope") is False


def test_format_job_includes_key_fields(tmp_path: Path) -> None:
    job = sched.create("review build", every_minutes=5, now=0.0)
    text = sched.format_job(job)
    assert job["id"] in text and "recurring" in text and "review build" in text


def test_store_file_is_owner_only(tmp_path: Path, monkeypatch: Any) -> None:
    import os
    sched.create("x", every_minutes=5, now=0.0)
    mode = os.stat(sched.STORE).st_mode & 0o777
    assert mode == 0o600
