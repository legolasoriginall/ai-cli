"""Tests for the skills subsystem (loader, catalogue, install, CLI)."""

import os
import subprocess
import sys
from typing import Any, cast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import skills as sk  # noqa: E402


SAMPLE = """---
name: sample-skill
description: A sample skill used by the tests.
when_to_use: sample; testing
metadata:
  requires:
    bins: [sh]
    os: [linux]
---

# Sample

Run {AI_BIN} from {SKILL_DIR}.
"""


def make_skill(tmp_path: Any, body: Any = SAMPLE, dirname: Any = "sample-skill") -> Path:
    path = tmp_path / dirname
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text(body, encoding="utf-8")
    return cast(Path, path)


def test_front_matter_parsing(tmp_path: Any) -> None:
    skill = sk.load_skill(make_skill(tmp_path))
    assert skill is not None
    assert skill.name == "sample-skill"
    assert skill.description.startswith("A sample skill")
    assert skill.when_to_use == "sample; testing"
    assert skill.metadata["requires"]["bins"] == ["sh"]
    assert skill.metadata["requires"]["os"] == ["linux"]
    assert skill.body.startswith("# Sample")
    assert skill.problems == []


def test_missing_front_matter_still_loads(tmp_path: Any) -> None:
    path = tmp_path / "plain"
    path.mkdir()
    (path / "SKILL.md").write_text("# Just text\n", encoding="utf-8")
    skill = sk.load_skill(path)
    assert skill is not None
    assert skill.name == "plain"
    assert skill.description == ""
    assert "no description" in skill.problems[0]


def test_invalid_name_is_replaced_by_dirname(tmp_path: Any) -> None:
    bad = SAMPLE.replace("name: sample-skill", "name: 'bad name with spaces'")
    skill = sk.load_skill(make_skill(tmp_path, bad, "dir-name"))
    assert skill is not None
    assert skill.name == "dir-name"


def test_render_substitutes_variables(tmp_path: Any) -> None:
    skill = sk.load_skill(make_skill(tmp_path))
    assert skill is not None
    rendered = skill.render()
    assert "{SKILL_DIR}" not in rendered
    assert "{AI_BIN}" not in rendered
    assert str(skill.path) in rendered


def test_render_truncates_long_bodies(tmp_path: Any) -> None:
    body = SAMPLE + ("x" * (sk.MAX_BODY_CHARS * 2))
    skill = sk.load_skill(make_skill(tmp_path, body))
    assert skill is not None
    rendered = skill.render()
    assert len(rendered) < sk.MAX_BODY_CHARS + 200
    assert "truncated" in rendered


def test_block_list_requirements(tmp_path: Any) -> None:
    body = SAMPLE.replace("    bins: [sh]", "    bins:\n      - sh\n      - ss")
    skill = sk.load_skill(make_skill(tmp_path, body))
    assert skill is not None
    assert skill.metadata["requires"]["bins"] == ["sh", "ss"]
    # Deeper nesting must not leak into the sibling key.
    assert skill.metadata["requires"]["os"] == ["linux"]


def test_ai_binary_is_never_reported_missing(monkeypatch: Any) -> None:
    """Skills requiring `ai` must work when the launcher is off PATH."""
    monkeypatch.delenv("AI_BIN", raising=False)
    skill = sk.Skill(
        name="x", description="d", body="b", path=Path("/tmp/x"),
        metadata={"requires": {"bins": ["ai"]}},
    )
    assert skill.constraints() == []


def test_ai_binary_is_available_even_without_launcher(monkeypatch: Any) -> None:
    """Regression: CI and bare `python -m pytest` have no `ai` on PATH.

    The old probe fell back to sys.argv[0], which is `pytest` there, so every
    skill requiring `ai` showed up as unavailable.
    """
    monkeypatch.setattr(sk.__dict__["shutil"], "which", lambda _name: None)
    monkeypatch.setattr(sys, "argv", ["pytest", "-q"])
    assert sk._binary_available("ai") is True
    assert sk._binary_available("definitely-not-a-real-binary-xyz") is False


def test_missing_binary_is_reported() -> None:
    skill = sk.Skill(
        name="x",
        description="d",
        body="b",
        path=Path("/tmp/x"),
        metadata={"requires": {"bins": ["definitely-not-a-real-binary-xyz"]}},
    )
    assert "missing binary" in skill.constraints()[0]


def test_builtin_skills_are_discoverable() -> None:
    found = sk.discover()
    for expected in (
        "disk-triage",
        "service-triage",
        "log-dig",
        "network-triage",
        "package-repair",
        "backup-restore",
        "llmfit-advisor",
    ):
        assert expected in found, expected
    for skill in found.values():
        assert skill.description, f"{skill.name} has no description"
        assert not skill.problems, f"{skill.name}: {skill.problems}"


def test_catalogue_lists_every_skill(monkeypatch: Any) -> None:
    monkeypatch.delenv("AI_SKILLS_OFF", raising=False)
    cat = sk.catalogue()
    assert "disk-triage" in cat
    assert "LOAD_SKILL" in cat


def test_catalogue_can_be_disabled(monkeypatch: Any) -> None:
    monkeypatch.setenv("AI_SKILLS_OFF", "1")
    assert sk.catalogue() == ""


def test_matching_ranks_relevant_first() -> None:
    hits = sk.matching("disk is full, no space left")
    assert hits and hits[0].name == "disk-triage"
    assert sk.matching("") == []


def test_env_dir_has_priority(tmp_path: Any, monkeypatch: Any) -> None:
    make_skill(tmp_path, SAMPLE.replace("A sample skill used by the tests.", "From env dir."))
    monkeypatch.setenv("AI_SKILLS_DIR", str(tmp_path))
    got = sk.get("sample-skill")
    assert got is not None
    assert got.description == "From env dir."
    assert sk.skill_dirs()[0] == tmp_path


def test_install_and_uninstall(tmp_path: Any, monkeypatch: Any) -> None:
    monkeypatch.setenv("AI_SKILLS_DIR", "")
    monkeypatch.setattr(sk, "USER_DIR", tmp_path / "user")
    source = make_skill(tmp_path / "src")
    dest = sk.install(source)
    assert (dest / "SKILL.md").is_file()
    with pytest.raises(FileExistsError):
        sk.install(source)
    assert sk.install(source, force=True) == dest
    assert sk.uninstall("sample-skill") is True
    assert not dest.exists()


def test_install_rejects_dir_without_skill_md(tmp_path: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(sk, "USER_DIR", tmp_path / "user")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError):
        sk.install(empty)


def test_builtin_skill_cannot_be_removed() -> None:
    with pytest.raises(PermissionError):
        sk.uninstall("disk-triage")


def test_helper_cli_list_and_show() -> None:
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    listed = subprocess.run(
        [sys.executable, str(ROOT / "ai_helper.py"), "skills", "list"],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert listed.returncode == 0
    assert "disk-triage" in listed.stdout

    shown = subprocess.run(
        [sys.executable, str(ROOT / "ai_helper.py"), "skills", "show", "log-dig"],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert shown.returncode == 0
    assert "Log digging" in shown.stdout

    missing = subprocess.run(
        [sys.executable, str(ROOT / "ai_helper.py"), "skills", "show", "nope"],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert missing.returncode == 1


def test_launcher_skills_lists_without_model() -> None:
    """`ai skills` must work with no model, no server and no network."""
    result = subprocess.run(
        [str(ROOT / "ai"), "skills"], capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "service-triage" in result.stdout


def test_bundled_skills_exist_and_load() -> None:
    """Every YAML/glob in pyproject.toml must point at a real skill folder.

    This is what breaks silently when a skill is renamed: the wheel keeps
    installing a path that no longer exists, and `ai skills` shows nothing.
    """
    for folder in sorted((ROOT / "skills").iterdir()):
        if not folder.is_dir():
            continue
        skill = sk.load_skill(folder)
        assert skill is not None, f"{folder.name} has no SKILL.md"
        assert not skill.problems, f"{folder.name}: {skill.problems}"
        assert skill.description


def test_pyproject_ships_every_skill() -> None:
    """A new skill folder with no data-files entry would vanish on pip install."""
    tomllib = pytest.importorskip("tomllib", reason="tomllib is stdlib on 3.11+; CI also runs 3.10")

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    data_files = config["tool"]["setuptools"]["data-files"]
    declared = set()
    for target, patterns in data_files.items():
        assert target.startswith("lib/ai-cli/skills/"), target
        for pattern in patterns:
            for match in ROOT.glob(pattern):
                if match.suffix == ".md" and match.name == "SKILL.md":
                    declared.add(match.parent.name)
                else:
                    declared.add(match.parent.parent.name)
    on_disk = {p.name for p in (ROOT / "skills").iterdir() if p.is_dir()}
    assert on_disk - declared == set(), f"not shipped: {sorted(on_disk - declared)}"


# ---------------------------------------------------------------------------
# Skill matching quality
#
# The old matcher counted shared words against a flattened haystack, so it could
# not answer "nginx returns 502" (no shared word) and answered "why is my
# network slow" with the *model-recommendation* skill, because both contain
# "slow". These tests pin the behaviours that replaced it.
# ---------------------------------------------------------------------------

MATCH_CASES = [
    ("disk is full", "disk-triage"),
    ("no space left on device", "disk-triage"),
    ("my service won't start", "service-triage"),
    ("nginx returns 502", "service-triage"),
    ("redis returns 503", "service-triage"),
    ("address already in use", "service-triage"),
    ("restart loop", "service-triage"),
    ("dns not resolving", "network-triage"),
    ("connection refused on port 5432", "network-triage"),
    ("why is my network slow", "network-triage"),
    ("high latency to the database", "network-triage"),
    ("dpkg lock error", "package-repair"),
    ("dpkg interrupted", "package-repair"),
    ("how do I fix a broken package", "package-repair"),
    ("backup before upgrade", "backup-restore"),
    ("find the error in my logs", "log-dig"),
    ("which model can I run on this machine", "llmfit-advisor"),
]


@pytest.mark.parametrize("query,expected", MATCH_CASES)
def test_matching_finds_the_right_skill(query: Any, expected: Any) -> None:
    hits = sk.matching(query, limit=3)
    assert hits, f"{query!r} matched nothing"
    assert hits[0].name == expected, (
        f"{query!r} -> {hits[0].name}, expected {expected}; "
        f"scores: {[(s, k.name) for s, k in sk.match_report(query)]}"
    )


def test_single_shared_word_does_not_decide_a_match() -> None:
    """'slow' appears in llmfit-advisor's triggers; that must not be enough.

    A one-word trigger is the easiest thing in the world to match by accident,
    and loading the wrong skill spends the model's attention on the wrong
    procedure. network-triage wins because its name names the subject.
    """
    hits = sk.matching("why is my network slow", limit=2)
    assert hits[0].name == "network-triage"
    assert "llmfit-advisor" not in [h.name for h in hits[:1]]


def test_matching_returns_nothing_rather_than_a_bad_guess() -> None:
    """No skill fits 'my laptop is slow' well; a wrong answer is worse than none."""
    hits = sk.matching("paint the kitchen a different colour")
    assert hits == []


def test_matching_handles_multi_symptom_tasks() -> None:
    """Both skills are legitimate; the point is that neither returns empty."""
    hits = {s.name for s in sk.matching("the disk is full and the service won't start", limit=3)}
    assert "disk-triage" in hits
    assert "service-triage" in hits


def test_trigger_alternatives_are_expanded() -> None:
    """"nginx/apache/redis returns 502" is three symptoms, not one phrase.

    Requiring every name at once made the trigger unmatchable by a user who
    types one of them, which is the only thing a user ever does.
    """
    for name in ("nginx returns 502", "apache returns 502", "redis returns 502"):
        assert sk.matching(name, limit=1)[0].name == "service-triage"
