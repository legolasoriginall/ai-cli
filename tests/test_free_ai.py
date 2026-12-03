"""Tests for automatic free-provider discovery and failover.

No test here touches the network: probes are injected, and the discovery cache
is redirected to a temp file. That is what makes the behaviour testable in CI
where neither the opencode CLI nor BlockRun is available.
"""

import time

import pytest

import free_ai as fa


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """Keep discovery cache and usage counters out of the user's home."""
    monkeypatch.setattr(fa, "CACHE_FILE", tmp_path / "discovery.json")
    import router

    monkeypatch.setattr(router, "USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.delenv("AI_OFFLINE", raising=False)


def probe(name, available, latency, models, reason=""):
    return lambda: fa.Provider(
        name=name, available=available, latency_ms=latency,
        models=models, reason=reason,
    )


def test_discover_ranks_reachable_first_then_latency():
    providers = fa.discover(probes={
        "slow": probe("slow", True, 900, ["m1"]),
        "fast": probe("fast", True, 40, ["m1", "m2"]),
        "down": probe("down", False, None, [], "endpoint unreachable"),
    })
    assert [p.name for p in providers] == ["fast", "slow", "down"]
    assert [p.rank for p in providers] == [1, 2, 3]


def test_discover_caches_and_refresh_bypasses_it():
    calls = []

    def counting():
        calls.append(1)
        return fa.Provider(name="one", available=True, models=["m"])

    fa.discover(probes={"one": counting})
    fa.discover(probes={"one": counting})
    assert len(calls) == 1
    fa.discover(refresh=True, probes={"one": counting})
    assert len(calls) == 2


def test_one_broken_probe_does_not_hide_the_others():
    def explode():
        raise RuntimeError("catalogue endpoint timed out")

    providers = fa.discover(probes={
        "broken": explode,
        "good": probe("good", True, 25, ["m"]),
    })
    assert providers[0].name == "good"
    assert providers[0].available
    assert "probe failed" in providers[1].reason


def test_discover_order_and_best_skip_unreachable():
    fa.discover(probes={
        "opencode": probe("opencode", False, None, [], "no CLI"),
        "blockrun": probe("blockrun", True, 80, ["m"]),
    })
    assert fa.discover_order() == ("blockrun",)
    assert fa.best().name == "blockrun"


def test_best_is_none_when_everything_is_down():
    fa.discover(probes={"a": probe("a", False, None, [])})
    assert fa.best() is None
    assert fa.discover_order() == ()


def test_auto_generate_fails_over_to_the_next_provider(monkeypatch):
    seen = []

    def fake_generate(name, model, prompt, system, history):
        seen.append(name)
        if name == "fast":
            raise RuntimeError("free usage limit")
        return "answer", "served-model"

    monkeypatch.setattr(fa, "_generate_one", fake_generate)
    result = fa.auto_generate("hi", order=("fast", "second"))
    assert result["answer"] == "answer"
    assert result["provider"] == "second"
    assert result["model"] == "served-model"
    assert result["tried"] == ["fast", "second"]
    assert "free usage limit" in result["errors"]["fast"]


def test_auto_generate_reports_all_failures(monkeypatch):
    def fail(name, model, prompt, system, history):
        raise RuntimeError(f"{name} down")

    monkeypatch.setattr(fa, "_generate_one", fail)
    result = fa.auto_generate("hi", order=("a", "b"))
    assert result["answer"] == ""
    assert result["provider"] == ""
    assert set(result["errors"]) == {"a", "b"}


def test_auto_generate_treats_empty_answer_as_failure(monkeypatch):
    calls = []

    def sometimes_empty(name, model, prompt, system, history):
        calls.append(name)
        return ("", "") if name == "first" else ("ok", "m")

    monkeypatch.setattr(fa, "_generate_one", sometimes_empty)
    result = fa.auto_generate("hi", order=("first", "second"))
    assert result["provider"] == "second"
    assert calls == ["first", "second"]


def test_generate_for_agent_returns_only_the_answer(monkeypatch):
    seen = {}

    def fake_auto(prompt, system="", history="", refresh=False):
        seen.update(prompt=prompt, system=system, history=history, refresh=refresh)
        return {"answer": "```bash\nuptime\n```", "provider": "blockrun", "tried": ["blockrun"]}

    monkeypatch.setattr(fa, "auto_generate", fake_auto)
    assert fa.generate_for_agent("task", system="sys", history="hist", refresh=True) == "```bash\nuptime\n```"
    assert seen == {"prompt": "task", "system": "sys", "history": "hist", "refresh": True}


def test_generate_for_agent_raises_with_tried_and_errors(monkeypatch):
    monkeypatch.setattr(fa, "auto_generate", lambda *a, **k: {
        "answer": "", "tried": ["opencode", "blockrun"],
        "errors": {"opencode": "usage limit", "blockrun": "timeout"},
    })
    with pytest.raises(RuntimeError) as exc:
        fa.generate_for_agent("task")
    message = str(exc.value)
    assert "opencode, blockrun" in message
    assert "usage limit" in message and "timeout" in message


def test_generate_for_agent_handles_no_registered_provider(monkeypatch):
    monkeypatch.setattr(fa, "auto_generate", lambda *a, **k: {
        "answer": "", "tried": [], "errors": {},
    })
    with pytest.raises(RuntimeError, match=r"tried: none"):
        fa.generate_for_agent("task")


def test_offline_mode_skips_network_probes(monkeypatch):
    monkeypatch.setenv("AI_OFFLINE", "1")
    monkeypatch.setattr("opencode_provider.is_available", lambda: False)

    def must_not_run():
        raise AssertionError("network probe ran in offline mode")

    providers = fa.discover(probes={"opencode": must_not_run, "blockrun": must_not_run})
    by_name = {p.name: p for p in providers}
    assert set(by_name) == {"opencode", "blockrun", "freellmapi"}
    assert by_name["opencode"].reason == "opencode CLI not installed"
    assert "offline" in by_name["blockrun"].reason
    assert "offline" in by_name["freellmapi"].reason


def test_format_discovery_shows_ranking_and_hint():
    providers = fa.discover(probes={
        "opencode": probe("opencode", True, 40, ["a", "b"]),
        "blockrun": probe("blockrun", False, None, [], "down"),
    })
    text = fa.format_discovery(providers)
    assert "rank" in text and "ready" in text and "offline" in text
    assert "Best: opencode" in text
    assert "ai free" in text


def test_usage_counters_are_shared_with_router(monkeypatch):
    import router

    recorded = []
    monkeypatch.setattr(router, "record", lambda name, ok: recorded.append((name, ok)))
    monkeypatch.setattr(fa, "_generate_one", lambda *a: ("ok", "m"))
    fa.auto_generate("hi", order=("blockrun",))
    assert recorded == [("blockrun", True)]


def test_router_uses_discovered_order_when_caller_did_not_choose(monkeypatch):
    import router

    monkeypatch.delenv("AI_OFFLINE", raising=False)
    monkeypatch.setattr(fa, "discover_order", lambda refresh=False: ("blockrun", "opencode"))
    monkeypatch.setattr(router, "_generate_local", lambda *a: (_ for _ in ()).throw(AssertionError("local should be skipped")))
    monkeypatch.setattr(router, "_generate_blockrun", lambda *a: "cloud answer")
    result = router.route("hi", order=router.DEFAULT_ORDER)
    assert result["answer"] == "cloud answer"
    assert result["provider"] == "blockrun"
    assert result["tried"] == ["local", "blockrun"]


def test_router_keeps_an_explicit_order(monkeypatch):
    import router

    monkeypatch.setattr(fa, "discover_order", lambda refresh=False: (_ for _ in ()).throw(AssertionError("should not discover")))
    monkeypatch.setattr(router, "_generate_opencode", lambda *a: "explicit")
    result = router.route("hi", order=("opencode",))
    assert result["answer"] == "explicit"


def test_cache_expiry_forces_a_new_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(fa, "CACHE_FILE", tmp_path / "old.json")
    calls = []

    def counting():
        calls.append(1)
        return fa.Provider(name="a", available=True, models=["m"])

    fa.discover(probes={"a": counting})
    data = fa.CACHE_FILE.read_text()
    import json
    doc = json.loads(data)
    doc["fetched"] = time.time() - fa.CACHE_TTL - 10
    fa.CACHE_FILE.write_text(json.dumps(doc))
    fa.discover(probes={"a": counting})
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# A damaged cache must degrade, never crash
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("payload", [
    '{"fetched": "yesterday", "providers": []}',
    '{"fetched": 1, "providers": {"opencode": {}}}',
    '{"fetched": 1, "providers": ["not-a-dict"]}',
    '[]',
    'not json at all',
])
def test_malformed_cache_is_ignored(payload):
    fa.CACHE_FILE.write_text(payload)
    assert fa._load_cache() is None
    # discovery falls back to probing instead of raising
    providers = fa.discover(probes={"x": probe("x", True, 5, ["m"])})
    assert [p.name for p in providers] == ["x"]


def test_string_latency_in_cache_does_not_break_ranking():
    provider = fa.Provider.from_dict({"name": "a", "available": True,
                                      "latency_ms": "120", "models": ["m"]})
    assert provider.latency_ms == 120
    assert fa.Provider.from_dict({"name": "a", "latency_ms": "junk"}).latency_ms is None


# ---------------------------------------------------------------------------
# Model choice follows the catalog when the catalog has moved on
# ---------------------------------------------------------------------------

def test_default_model_is_kept_while_the_provider_still_lists_it():
    catalog = {"opencode": fa.Provider("opencode", True, [fa.DEFAULT_MODELS["opencode"]])}
    assert fa.model_for("opencode", catalog) == fa.DEFAULT_MODELS["opencode"]


def test_a_retired_default_falls_back_to_the_catalog():
    """Pinning a model the provider dropped means every request 404s."""
    catalog = {"opencode": fa.Provider("opencode", True, ["opencode/new-free-model"])}
    assert fa.model_for("opencode", catalog) == "opencode/new-free-model"


def test_an_empty_catalog_keeps_the_default():
    assert fa.model_for("blockrun", {}) == fa.DEFAULT_MODELS["blockrun"]
    assert fa.model_for("blockrun", None) == fa.DEFAULT_MODELS["blockrun"]


def test_a_catalog_without_models_keeps_the_default():
    catalog = {"opencode": fa.Provider("opencode", True, [])}
    assert fa.model_for("opencode", catalog) == fa.DEFAULT_MODELS["opencode"]


def test_auto_generate_asks_for_a_model_the_provider_advertises(monkeypatch):
    asked = {}

    def fake_generate(name, model, prompt, system, history):
        asked[name] = model
        return "answer", model

    monkeypatch.setattr(fa, "_generate_one", fake_generate)
    monkeypatch.setattr(fa, "_record_usage", lambda *a, **k: None)
    monkeypatch.setattr(fa, "discover_order", lambda refresh=False: ("opencode",))
    monkeypatch.setattr(fa, "discover_catalog", lambda refresh=False: {
        "opencode": fa.Provider("opencode", True, ["opencode/fresh-free"]),
    })
    result = fa.auto_generate("hi")
    assert asked["opencode"] == "opencode/fresh-free"
    assert result["model"] == "opencode/fresh-free"


def test_auto_generate_with_an_explicit_order_does_not_discover(monkeypatch):
    monkeypatch.setattr(fa, "discover_catalog", lambda **k: pytest.fail("must not discover"))
    monkeypatch.setattr(fa, "_generate_one", lambda name, model, *a: ("ok", model))
    monkeypatch.setattr(fa, "_record_usage", lambda *a, **k: None)
    result = fa.auto_generate("hi", order=("blockrun",))
    assert result["model"] == fa.DEFAULT_MODELS["blockrun"]


# ---------------------------------------------------------------------------
# freellmapi registration
# ---------------------------------------------------------------------------

def test_freellmapi_registered_everywhere():
    assert "freellmapi" in fa.DEFAULT_MODELS
    assert "freellmapi" in fa.PROVIDER_NAMES
    assert "freellmapi" in fa.PROBES
    assert callable(fa.PROBES["freellmapi"])


def test_freellmapi_default_model_is_free():
    import freellmapi_provider as fl

    assert fa.DEFAULT_MODELS["freellmapi"] == fl.DEFAULT_MODEL
    assert fl.DEFAULT_MODEL in fl.FREE_MODELS


def test_generate_one_freellmapi_branch(monkeypatch):
    seen = {}

    def fake_generate(prompt, model, system, history, timeout=120, return_served=False):
        seen.update(prompt=prompt, model=model, system=system, history=history, return_served=return_served)
        return "freellmapi answer", "served-model"

    monkeypatch.setattr("freellmapi_provider.generate", fake_generate)
    text, served = fa._generate_one("freellmapi", "gpt-4o-mini", "hi", "sys", "hist")
    assert text == "freellmapi answer"
    assert served == "served-model"
    assert seen == {"prompt": "hi", "model": "gpt-4o-mini", "system": "sys", "history": "hist", "return_served": True}


def test_offline_providers_includes_freellmapi(monkeypatch):
    monkeypatch.setenv("AI_OFFLINE", "1")
    providers = fa.discover(probes={"opencode": lambda: fa.Provider("opencode", True, 5, ["m"])})
    by_name = {p.name: p for p in providers}
    assert "freellmapi" in by_name
    assert "offline" in by_name["freellmapi"].reason
    assert by_name["freellmapi"].available is False


# ---------------------------------------------------------------------------
# router dispatches to freellmapi
# ---------------------------------------------------------------------------

def test_router_default_order_includes_freellmapi():
    import router

    assert "freellmapi" in router.DEFAULT_ORDER


def test_router_route_uses_freellmapi(monkeypatch):
    import router

    calls = []
    monkeypatch.setattr(router, "_generate_local", lambda *a: (_ for _ in ()).throw(RuntimeError("local down")))
    monkeypatch.setattr(router, "_generate_opencode", lambda *a: (_ for _ in ()).throw(RuntimeError("opencode down")))
    monkeypatch.setattr(router, "_generate_blockrun", lambda *a: (_ for _ in ()).throw(RuntimeError("blockrun down")))

    def fake_fl(prompt, model, system):
        calls.append((prompt, model, system))
        return "freellmapi cloud answer"

    monkeypatch.setattr(router, "_generate_freellmapi", fake_fl)
    result = router.route("hello", order=("freellmapi",))
    assert result["answer"] == "freellmapi cloud answer"
    assert result["provider"] == "freellmapi"
    assert calls[0][0] == "hello"


# ---------------------------------------------------------------------------
# ai_helper.cmd_free / cmd_models with freellmapi
# ---------------------------------------------------------------------------


def test_cmd_free_provider_freellmapi(monkeypatch, capsys):
    """ai free --provider freellmapi <q> routes only to freellmapi."""
    import ai_helper

    called = {}

    def fake_auto(prompt, system="", history="", refresh=False, order=None):
        called.update(prompt=prompt, system=system, history=history, refresh=refresh, order=order)
        return {"answer": "freellmapi says hi", "provider": "freellmapi",
                "model": "gpt-4o-mini", "tried": ["freellmapi"], "errors": {}}

    monkeypatch.setattr("free_ai.auto_generate", fake_auto)
    code = ai_helper.cmd_free(["--provider=freellmapi", "salam"])
    assert code == 0
    out = capsys.readouterr().out
    assert "freellmapi says hi" in out
    assert called["order"] == ("freellmapi",)


def test_cmd_free_no_failure_reports_provider(monkeypatch, capsys):
    """ai free --provider freellmapi --no-failover reports the provider error."""
    import ai_helper

    def fake_auto(prompt, system="", history="", refresh=False, order=None):
        return {"answer": "", "provider": "", "model": "", "tried": ["freellmapi"],
                "errors": {"freellmapi": "endpoint down"}}

    monkeypatch.setattr("free_ai.auto_generate", fake_auto)
    code = ai_helper.cmd_free(["--provider=freellmapi", "--no-failover", "salam"])
    assert code == 1
    err = capsys.readouterr().err
    assert "freellmapi" in err and "endpoint down" in err


def test_cmd_models_freellmapi(monkeypatch, capsys):
    """ai models --provider freellmapi lists the catalogue."""
    import ai_helper

    catalog = {"freellmapi": fa.Provider("freellmapi", True, ["gpt-4o-mini", "gpt-3.5-turbo"], latency_ms=40)}
    monkeypatch.setattr("free_ai.discover_catalog", lambda refresh=False: catalog)
    code = ai_helper.cmd_models(["--provider=freellmapi"])
    assert code == 0
    out = capsys.readouterr().out
    assert "gpt-4o-mini" in out
    assert "gpt-3.5-turbo" in out


def test_cmd_models_unknown_provider_errors(monkeypatch, capsys):
    import ai_helper

    code = ai_helper.cmd_models(["--provider=nosuchprovider"])
    assert code == 1
    err = capsys.readouterr().err
    assert "unknown free provider" in err


