"""Tests for one-shot and recurring scheduled tasks (`ai schedule`)."""

import time

import pytest

import schedule as sched


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(sched, "STORE", tmp_path / "schedule.json")
    return sched.STORE


def test_create_one_shot_and_list(tmp_path):
    job = sched.create("Summarise the diff", cwd=str(tmp_path), now=1000.0)
    assert job["kind"] == "once" and job["status"] == "pending"
    assert job["next_run"] == 1000.0
    jobs = sched.list_jobs()
    assert len(jobs) == 1 and jobs[0]["id"] == job["id"]


def test_create_recurring_has_interval(tmp_path):
    job = sched.create("Daily review", every_minutes=1440, now=1000.0)
    assert job["kind"] == "recurring"
    assert job["interval"] == 1440 * 60
    assert job["next_run"] == 1000.0 + 1440 * 60


def test_create_clamps_short_interval(tmp_path):
    job = sched.create("Frequent", every_minutes=0.01, now=0.0)
    assert job["interval"] == sched.MIN_INTERVAL_SECONDS


def test_create_at_rfc3339(tmp_path):
    job = sched.create("Do it", at="2030-01-01T00:00:00Z", now=0.0)
    expected = sched.parse_at("2030-01-01T00:00:00Z")
    assert job["next_run"] == expected


def test_create_prompt_from_file(tmp_path):
    f = tmp_path / "prompt.md"
    f.write_text("  check the build  ", encoding="utf-8")
    job = sched.create("", prompt_file=str(f), now=0.0)
    assert job["prompt"] == "check the build"


def test_create_rejects_empty_prompt(tmp_path):
    with pytest.raises(ValueError):
        sched.create("   ", now=0.0)


def test_create_rejects_conflicting_time_options(tmp_path):
    with pytest.raises(ValueError):
        sched.create("x", in_minutes=5, every_minutes=5, now=0.0)


def test_due_jobs_only_pending_and_due(tmp_path):
    sched.create("due now", in_minutes=0, now=0.0)
    sched.create("future", in_minutes=30, now=0.0)
    future = sched.list_jobs()[1]
    sched.pause(future["id"])
    due = sched.due_jobs(now=0.0)
    assert len(due) == 1 and due[0]["prompt"] == "due now"


def test_record_one_shot_marks_done(tmp_path):
    job = sched.create("once", in_minutes=0, now=0.0)
    assert sched.record_run(job["id"], now=0.0)
    updated = sched.list_jobs()[0]
    assert updated["status"] == "done" and updated["runs"] == 1
    assert sched.due_jobs(now=999.0) == []


def test_record_recurring_advances_and_catches_up(tmp_path):
    job = sched.create("daily", every_minutes=60, now=0.0)
    interval = job["interval"]
    # Downtime: now is 2.5 intervals later; one catch-up run, next interval resumes.
    assert sched.record_run(job["id"], now=interval * 2.5)
    updated = sched.list_jobs()[0]
    assert updated["status"] == "pending" and updated["runs"] == 1
    assert updated["next_run"] == interval * 3


def test_pause_resume_cancel(tmp_path):
    job = sched.create("x", every_minutes=60, now=0.0)
    assert sched.pause(job["id"])
    assert sched.list_jobs()[0]["status"] == "paused"
    assert sched.due_jobs(now=time.time() + 99999) == []
    assert sched.resume(job["id"])
    assert sched.list_jobs()[0]["status"] == "pending"
    assert sched.cancel(job["id"])
    assert sched.list_jobs()[0]["status"] == "cancelled"


def test_partial_id_prefix_matches(tmp_path):
    job = sched.create("x", every_minutes=60, now=0.0)
    assert sched.pause(job["id"][:4])
    assert sched.list_jobs()[0]["status"] == "paused"


def test_unknown_job_returns_false(tmp_path):
    assert sched.pause("nope") is False
    assert sched.record_run("nope") is False


def test_format_job_includes_key_fields(tmp_path):
    job = sched.create("review build", every_minutes=5, now=0.0)
    text = sched.format_job(job)
    assert job["id"] in text and "recurring" in text and "review build" in text


def test_store_file_is_owner_only(tmp_path, monkeypatch):
    import os
    sched.create("x", every_minutes=5, now=0.0)
    mode = os.stat(sched.STORE).st_mode & 0o777
    assert mode == 0o600


def test_save_is_atomic_and_leaves_no_tmp(tmp_path, monkeypatch):
    """A save must not leave a partial store or a stray .tmp file behind."""
    import json
    import os

    sched.create("first", every_minutes=5, now=0.0)
    sched.create("second", every_minutes=5, now=0.0)
    # Valid, complete JSON with both jobs.
    data = json.loads(sched.STORE.read_text(encoding="utf-8"))
    assert {j["prompt"] for j in data["jobs"]} == {"first", "second"}
    # No leftover temp files from the atomic write.
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []
    assert oct(os.stat(sched.STORE).st_mode & 0o777) == "0o600"


def test_write_private_survives_short_writes(tmp_path, monkeypatch):
    """A short os.write() must still produce a complete file (loop until done)."""
    import os

    import redaction

    real_write = os.write
    state = {"short": False}

    def flaky_write(fd, data):
        # First call writes only one byte, then behave normally.
        if not state["short"]:
            state["short"] = True
            return real_write(fd, data[:1])
        return real_write(fd, data)

    monkeypatch.setattr(redaction.os, "write", flaky_write)
    target = tmp_path / "out.txt"
    payload = "x" * 5000
    redaction.write_private(target, payload)
    assert target.read_text(encoding="utf-8") == payload
