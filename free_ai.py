"""Automatic discovery and use of free AI providers.

The repository already ships two keyless providers (OpenCode via a local CLI,
BlockRun via a public HTTP endpoint) but callers had to name one by hand and
the failover path only ever tried OpenCode. That makes "free" depend on the
user knowing which free service happens to be reachable right now.

This module removes that knowledge requirement:

  * ``discover()`` probes every registered free provider, reads its live model
    catalogue, measures latency and caches the result.
  * ``discover_order()`` turns that into a ranked list of providers that are
    actually reachable, so a saturated or offline one is simply skipped.
  * ``auto_generate()`` tries them in that order and returns the answer plus
    which provider *and model* served it.

Nothing here stores a key or uploads usage data. The only persistent state is
a local cache of discovery results and the success/failure counters already
kept by ``router``.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

CACHE_FILE = Path(
    os.environ.get(
        "AI_FREE_AI_CACHE",
        os.path.expanduser("~/.cache/ai-cli/free-ai-providers.json"),
    )
)
CACHE_TTL = 1800  # seconds; a provider's reachability does not change by the minute

# Per-provider cache TTL overrides. Free endpoints can be flaky, so freellmapi
# is re-probed more often than the others.
PROVIDER_TTL = {
    "freellmapi": 300,
    "blockrun": CACHE_TTL,
    "opencode": CACHE_TTL,
}


def _provider_ttl(name: str) -> int:
    return PROVIDER_TTL.get(name, CACHE_TTL)

# Default models used when a caller asks for a provider but not a model.
DEFAULT_MODELS = {
    "opencode": "opencode/hy4-flash-free",
    "blockrun": "nvidia/nemotron-3.5-lightning",
    "freellmapi": "gpt-4o-mini",
}

# A provider can fail in two different ways: it is unreachable (discovery
# catches that) or it answers a catalog request but refuses a particular
# generation (auto_generate catches that by trying the next one).
PROVIDER_NAMES = ("opencode", "blockrun", "freellmapi")


@dataclass
class Provider:
    """One provider's live state."""

    name: str
    available: bool = False
    models: list[str] = field(default_factory=list)
    latency_ms: int | None = None
    reason: str = ""
    rank: int = 0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "available": self.available,
            "models": self.models,
            "latency_ms": self.latency_ms,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Provider":
        try:
            latency = int(data["latency_ms"]) if data.get("latency_ms") is not None else None
        except (TypeError, ValueError):
            latency = None
        return cls(
            name=str(data.get("name", "")),
            available=bool(data.get("available", False)),
            models=[str(m) for m in data.get("models", []) if str(m).strip()],
            latency_ms=latency,
            reason=str(data.get("reason", "")),
        )


def _probe_opencode() -> Provider:
    """OpenCode needs a local CLI; its catalog may still be fetched live."""
    from opencode_provider import is_available, list_models

    available = is_available()
    start = time.perf_counter()
    models = list_models() if available else []
    latency = int((time.perf_counter() - start) * 1000)
    return Provider(
        name="opencode",
        available=available and bool(models),
        models=models,
        latency_ms=latency,
        reason="" if available else "opencode CLI not installed",
    )


def _probe_blockrun() -> Provider:
    """BlockRun needs no key; reachability is the only question."""
    from blockrun_provider import is_available, list_models

    start = time.perf_counter()
    available = is_available(timeout=3)
    latency = int((time.perf_counter() - start) * 1000)
    models = list_models() if available else []
    return Provider(
        name="blockrun",
        available=available and bool(models),
        models=models,
        latency_ms=latency,
        reason="" if available else "endpoint unreachable",
    )


def _probe_freellmapi() -> Provider:
    """freellmapi needs no key; reachability is the only question."""
    from freellmapi_provider import is_available, list_models

    start = time.perf_counter()
    available = is_available(timeout=3)
    latency = int((time.perf_counter() - start) * 1000)
    models = list_models() if available else []
    return Provider(
        name="freellmapi",
        available=available and bool(models),
        models=models,
        latency_ms=latency,
        reason="" if available else "endpoint unreachable",
    )


# Registered probes. Adding a free provider means adding one function here and
# one entry in DEFAULT_MODELS/GENERATORS — callers never change.
PROBES = {
    "opencode": _probe_opencode,
    "blockrun": _probe_blockrun,
    "freellmapi": _probe_freellmapi,
}


def _load_cache(max_age: float = CACHE_TTL) -> list[Provider] | None:
    """Read the discovery cache, treating any malformed shape as "no cache".

    A cache is a convenience; it must never be the reason `ai free` crashes.
    ``fetched`` was converted outside the try, so a hand-edited or truncated
    file raised ValueError, and a non-list ``providers`` raised AttributeError
    inside ``from_dict``.
    """
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        fetched = float(data.get("fetched", 0))
    except (TypeError, ValueError):
        return None
    if time.time() - fetched > max_age:
        return None
    entries = data.get("providers")
    if not isinstance(entries, list):
        return None
    return [Provider.from_dict(item) for item in entries if isinstance(item, dict)]


def _save_cache(providers: list[Provider]) -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(
            json.dumps(
                {"fetched": time.time(), "providers": [p.to_dict() for p in providers]},
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def _rank(providers: list[Provider]) -> list[Provider]:
    """Reachable first, then latency, then catalogue size as a tiebreak."""
    providers.sort(
        key=lambda p: (
            not p.available,
            p.latency_ms if p.latency_ms is not None else 10**9,
            -len(p.models),
            p.name,
        )
    )
    for index, provider in enumerate(providers, 1):
        provider.rank = index
    return providers


def _offline_providers() -> list[Provider]:
    """Respect AI_OFFLINE: use the cache, then local checks only."""
    cached = _load_cache()
    if cached is not None:
        return cached
    from opencode_provider import FREE_MODELS, is_available

    available = is_available()
    return _rank([
        Provider(
            name="opencode",
            available=available,
            models=list(FREE_MODELS) if available else [],
            reason="" if available else "opencode CLI not installed",
        ),
        Provider(name="blockrun", reason="offline mode (AI_OFFLINE=1)"),
        Provider(name="freellmapi", reason="offline mode (AI_OFFLINE=1)"),
    ])


def discover(refresh: bool = False, probes: dict | None = None) -> list[Provider]:
    """Probe each free provider. Uses the cache unless ``refresh`` is set.

    ``probes`` is injectable so tests can simulate an offline or saturated
    provider without touching the network. A probe that throws is recorded as
    unavailable: one broken provider must never hide the others.
    """
    if os.environ.get("AI_OFFLINE", "").lower() in ("1", "true", "yes"):
        return _offline_providers()
    if not refresh:
        cached = _load_cache()
        if cached is not None:
            try:
                fetched = float(json.loads(CACHE_FILE.read_text(encoding="utf-8")).get("fetched", 0))
            except (OSError, ValueError, AttributeError):
                fetched = 0
            age = time.time() - fetched
            stale = [p.name for p in cached if age > _provider_ttl(p.name)]
            if stale:
                # Re-probe only the providers whose per-provider TTL expired;
                # keep the rest from the cache so one flaky endpoint does not
                # force a full re-discovery.
                by_name = {p.name: p for p in cached}
                for name in stale:
                    probe = PROBES.get(name)
                    if probe is None:
                        continue
                    try:
                        by_name[name] = probe()
                    except Exception as exc:  # noqa: BLE001 - a probe must not abort discovery
                        by_name[name] = Provider(
                            name=name, reason=f"probe failed: {str(exc)[:160]}"
                        )
                cached = list(by_name.values())
                _save_cache(cached)
            return _rank(cached)

    results: list[Provider] = []
    for name, probe in (probes or PROBES).items():
        try:
            results.append(probe())
        except Exception as exc:  # noqa: BLE001 - a probe must not abort discovery
            results.append(
                Provider(name=name, reason=f"probe failed: {str(exc)[:160]}")
            )
    results = _rank(results)
    _save_cache(results)
    return results


def discover_order(refresh: bool = False) -> tuple[str, ...]:
    """Names of reachable providers, best first."""
    return tuple(p.name for p in discover(refresh=refresh) if p.available)


def discover_catalog(refresh: bool = False) -> dict[str, "Provider"]:
    """Reachable providers with their live model lists, keyed by name."""
    return {provider.name: provider for provider in discover(refresh=refresh)}


def model_for(name: str, catalog: dict[str, "Provider"] | None = None) -> str:
    """Which model to ask for, given what the provider actually advertises.

    ``DEFAULT_MODELS`` is a hand-picked fallback: it is the model known to
    answer well, and it is what a cold start has to use. But a provider that
    retires or renames a model keeps advertising the new one, so pinning the
    default forever means every request 404s on a model that no longer exists.
    The rule is therefore: keep the default while the catalog still lists it,
    otherwise follow the catalog.
    """
    known = DEFAULT_MODELS.get(name, "")
    provider = (catalog or {}).get(name)
    models = list(provider.models) if provider else []
    if not models:
        return known
    if known and known in models:
        return known
    return models[0]


def best(refresh: bool = False) -> Provider | None:
    """The provider most likely to answer a generation right now."""
    for provider in discover(refresh=refresh):
        if provider.available and provider.models:
            return provider
    return None


def _generate_one(name: str, model: str, prompt: str, system: str, history: str) -> tuple[str, str]:
    """Generate once; return (text, model that actually served it)."""
    if name == "blockrun":
        from blockrun_provider import generate

        text, served = generate(
            prompt, model=model, system=system, history=history, return_served=True
        )
        return text, served
    if name == "opencode":
        from opencode_provider import generate

        return generate(prompt, model=model, system=system, history=history), model
    if name == "freellmapi":
        from freellmapi_provider import generate

        text, served = generate(
            prompt, model=model, system=system, history=history, return_served=True
        )
        return text, served
    raise ValueError(f"unknown free provider: {name}")


def auto_generate(
    prompt: str,
    system: str = "",
    history: str = "",
    refresh: bool = False,
    order: tuple[str, ...] | None = None,
) -> dict:
    """Answer using the best free provider available, with automatic failover.

    Returns ``{'answer', 'provider', 'model', 'tried', 'errors'}``. An empty
    answer means every provider failed; the caller can report ``errors``.
    """
    explicit = order is not None
    order = order if order is not None else discover_order(refresh=refresh)
    # discover_order() has already refreshed the cache when asked, so reading it
    # back here costs a JSON parse, not a second round of probes.
    catalog = {} if explicit else discover_catalog(refresh=False)
    tried: list[str] = []
    errors: dict[str, str] = {}
    for name in order:
        tried.append(name)
        model = model_for(name, catalog)
        try:
            text, served = _generate_one(name, model, prompt, system, history)
            if not text or not text.strip():
                raise RuntimeError("empty response")
            _record_usage(name, True)
            return {
                "answer": text.strip(),
                "provider": name,
                "model": served or model,
                "tried": tried,
                "errors": errors,
            }
        except Exception as exc:  # noqa: BLE001 - failover is the whole point
            errors[name] = str(exc)[:200]
            _record_usage(name, False)
    return {"answer": "", "provider": "", "model": "", "tried": tried, "errors": errors}


def generate_for_agent(
    prompt: str,
    system: str = "",
    history: str = "",
    refresh: bool = False,
) -> str:
    """A ``generate(prompt, system=...)`` callable backed by free providers.

    ``run_autopilot`` (and the ReAct agent) expect one string back and treat an
    exception as a failed step. :func:`auto_generate` instead returns a report
    dictionary, so callers would have to repeat the "no provider answered"
    check and lose the tried/errors detail. This adapter keeps failover in one
    place and turns total failure into an actionable error.
    """
    result = auto_generate(
        prompt, system=system, history=history, refresh=refresh
    )
    if result["answer"]:
        return result["answer"]
    tried = ", ".join(result["tried"]) or "none"
    errors = "; ".join(
        f"{name}: {error}" for name, error in result["errors"].items()
    )
    detail = f" ({errors})" if errors else ""
    raise RuntimeError(f"no free provider answered (tried: {tried}){detail}")


def _record_usage(name: str, ok: bool) -> None:
    """Reuse the router's local counters instead of keeping a second set."""
    try:
        import router

        router.record(name, ok)
    except Exception:  # noqa: BLE001 - statistics must never break generation
        pass


def format_discovery(providers: list[Provider] | None = None) -> str:
    """Human-readable view of what auto-discovery currently sees."""
    providers = providers if providers is not None else discover()
    lines = [
        "Free AI providers (auto-discovered; no key required)",
        f"{'rank':<5}{'provider':<12}{'status':<10}{'latency':<10}{'models':<8}note",
    ]
    for provider in providers:
        status = "ready" if provider.available else "offline"
        latency = f"{provider.latency_ms}ms" if provider.latency_ms is not None else "-"
        lines.append(
            f"{provider.rank:<5}{provider.name:<12}{status:<10}{latency:<10}"
            f"{len(provider.models):<8}{provider.reason}"
        )
    ready = [p.name for p in providers if p.available]
    if ready:
        lines.append("")
        lines.append(f"Best: {ready[0]} — `ai free \"your question\"` uses it automatically.")
        lines.append("A failed generation fails over to the next ready provider.")
    else:
        lines.append("")
        lines.append("No free provider is reachable right now. Try `ai free --list --refresh`.")
    return "\n".join(lines)


__all__ = [
    "Provider",
    "PROVIDER_NAMES",
    "DEFAULT_MODELS",
    "CACHE_FILE",
    "discover",
    "discover_order",
    "best",
    "auto_generate",
    "generate_for_agent",
    "format_discovery",
]
