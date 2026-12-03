"""`ai explain` must obey the configured provider and AI_OFFLINE.

It used to call a hardcoded free cloud model before anything else, so
AI_OFFLINE=1 still produced a network request, and the local fallback ignored
the model the user configured.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_helper


def _no_network(*_args, **_kwargs):
    raise AssertionError("explain tried a cloud provider while AI_OFFLINE=1")


def test_explain_skips_cloud_when_offline(monkeypatch, capsys):
    monkeypatch.setenv("AI_OFFLINE", "1")
    monkeypatch.setattr(ai_helper, "_generate_cloud", _no_network)
    seen = {}

    def fake_batch(model, prompt, *_args):
        seen["model"] = model
        return "explained"

    monkeypatch.setitem(sys.modules, "ai_engine", type(sys)("ai_engine"))
    sys.modules["ai_engine"].batch_generate = fake_batch

    assert ai_helper.cmd_explain(["tar -xzf"]) == 0
    assert "explained" in capsys.readouterr().out
    assert seen["model"]


def test_explain_uses_the_configured_local_model(monkeypatch, capsys):
    monkeypatch.delenv("AI_OFFLINE", raising=False)
    monkeypatch.setenv("AI_MODEL", "some/custom-model")
    monkeypatch.setenv("AI_PROVIDER", "local")
    monkeypatch.setattr(ai_helper, "_generate_cloud", _no_network)
    seen = {}

    def fake_batch(model, prompt, *_args):
        seen["model"] = model
        return "ok"

    monkeypatch.setitem(sys.modules, "ai_engine", type(sys)("ai_engine"))
    sys.modules["ai_engine"].batch_generate = fake_batch

    assert ai_helper.cmd_explain(["rsync"]) == 0
    assert seen["model"] == "some/custom-model"


def test_explain_uses_the_configured_cloud_provider(monkeypatch, capsys):
    monkeypatch.delenv("AI_OFFLINE", raising=False)
    monkeypatch.setenv("AI_PROVIDER", "opencode")
    monkeypatch.setenv("AI_MODEL", "opencode/big-pickle")
    seen = {}

    def fake_cloud(model, payload):
        seen["model"] = model
        return "cloud answer"

    monkeypatch.setattr(ai_helper, "_generate_cloud", fake_cloud)

    assert ai_helper.cmd_explain(["awk"]) == 0
    assert seen["model"] == "opencode/big-pickle"
    assert "cloud answer" in capsys.readouterr().out


def test_explain_without_a_topic_is_a_usage_error(capsys):
    assert ai_helper.cmd_explain([]) == 1
    assert "Usage: ai explain" in capsys.readouterr().err
