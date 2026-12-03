"""Tests for the expanded Linux catalogue and expert guidance."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import linux_expert
import linux_guides as guides
import linux_kb


def test_catalogue_is_substantially_expanded():
    assert linux_kb.command_count() >= 200


def test_no_duplicate_commands():
    names = [entry[0] for entry in linux_kb.COMMANDS]
    assert len(names) == len(set(names))


def test_new_categories_are_present():
    categories = linux_kb.all_categories()
    assert "Wireless" in categories
    assert "Security" in categories


def test_wifi_and_security_tools_are_searchable():
    names = [entry[0] for entry in linux_kb.retrieve_relevant("wifi scan wireless network")]
    assert "iw" in names or "iwlist" in names or "nmcli" in names
    names = [entry[0] for entry in linux_kb.retrieve_relevant("verify tls certificate")]
    assert "openssl" in names or "curl" in names


def test_guides_cover_the_high_risk_tools():
    for name in ("find", "rm", "dd", "chmod", "systemctl", "ssh", "tcpdump", "iw"):
        assert name in guides.GUIDES or name in [e[0] for e in linux_kb.COMMANDS]


def test_guide_has_all_sections():
    data = guides.guide("df")
    assert data["when"]
    assert len(data["gotchas"]) >= 3
    assert data["safety"]
    assert data["related"]
    assert data["recipe"]


def test_destructive_tools_have_real_guides():
    """Catalogue presence is not guidance: these tools need explicit gotchas."""
    for name in ("rm", "mkfs", "cryptsetup", "nft"):
        data = guides.guide(name)
        assert data["when"] and data["safety"] and data["recipe"], name
        assert len(data["gotchas"]) >= 4, name


def test_every_guide_is_complete():
    for name, data in guides.GUIDES.items():
        assert data["when"], name
        assert len(data["gotchas"]) >= 3, name
        assert data["safety"] and data["related"] and data["recipe"], name


def test_format_guide_is_readable():
    text = guides.format_guide("df")
    for token in ("Use when:", "Gotchas:", "Safety:", "Example:", "Related:"):
        assert token in text


def test_unknown_guide_suggests_search():
    text = guides.format_guide("not-a-real-tool")
    assert "ai tools" in text


def test_search_is_ranked_not_alphabetical():
    results = guides.search("df disk usage filesystem")
    assert results and results[0] == "df"


def test_playbook_matches_paraphrased_task():
    found = guides.playbook("the disk is full")
    assert found and found[0] == "disk full"


def test_playbook_has_ordered_steps():
    text = guides.format_playbook("service down")
    assert "1." in text and "2." in text


def test_expert_context_includes_guidance_for_disk_task():
    context = linux_expert.build_linux_context("disk is full", with_probe=False)
    assert "Expert tool guidance" in context
    assert "Expert playbook: disk full" in context


def test_expert_context_without_kb_has_no_guidance():
    context = linux_expert.build_linux_context("disk is full", with_probe=False, with_kb=False)
    assert "Expert tool guidance" not in context
    assert "Linux command reference" not in context
