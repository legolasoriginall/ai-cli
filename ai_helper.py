"""Unified CLI helper for ai-cli.

Bundles all small Python-side operations into a single interpreter call so
the bash launcher does not spawn 3-5 separate Python processes per turn.
Used internally by the `ai` shell script.

Usage:
    ai_helper.py <command> [args...]

Commands:
    running              -> exit 0 if server is up, 1 otherwise
    ready                -> exit 0 only when the server's model is loaded
    guard <cmd> [yes] [mode] -> permission + dangerous-command gate
    audit-shell <cmd> <code> [mode] -> record an executed command (stdin = output)
    generate args...     -> generate via server (JSON payload or positional args)
    extract              -> read stdin, print extracted bash command
    summarize            -> read stdin, print trimmed output
    save <name>          -> read stdin, save chat session
    load <name>          -> print saved session history
    help <response>      -> detect & print tool help
    compose <json>       -> compose prompt from parts, print result
    pentest <sub>        -> scope-gated, non-destructive security assessment

NOTE: this module deliberately avoids importing torch/transformers (~14s cold
start). All chat/agent bookkeeping therefore costs only ~0.2s per call.
"""

import json
import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, cast

if TYPE_CHECKING:
    import wifi_pentest


def _actionable_error(base: str, hint: str = "") -> str:
    """Format an error with an actionable hint."""
    if hint:
        return f"Error: {base}\nHint: {hint}"
    return f"Error: {base}"


def _permission_hint(path: str, kind: str) -> str:
    return f"Run: ai grant {path} {kind}"


def _scope_hint(host: str) -> str:
    return f"Run: ai pentest init --host {host} --by 'Your Name (reason)'"


def _model_hint(model: str) -> str:
    return f"Try: ai free --list --refresh  or  ai --provider local -m {model}"

from ai_client import generate, is_ready, is_running
from ai_utils import compose_prompt, extract_bash_command
from linux_expert import summarize_output
from session import load_session, save_session

# Keys accepted in a JSON generate payload.
PAYLOAD_KEYS = (
    "prompt", "max_new_tokens", "history", "system", "command_only",
    "temperature", "top_p", "model", "session", "failover", "provider",
)


def _payload_from_args(args: list[str]) -> dict[str, Any]:
    """Build a generate payload from positional arguments.

    Convention (matches the bash launcher):
        prompt max_tokens history system command_only temperature top_p model session failover
    """
    padded = list(args) + [""] * 10

    def num(value: str, cast: Callable[[str], Any], default: Any) -> Any:
        try:
            return cast(value)
        except (TypeError, ValueError):
            return default

    return {
        "prompt": padded[0],
        "max_new_tokens": num(padded[1], int, 150),
        "history": padded[2],
        "system": padded[3],
        "command_only": padded[4] in ("1", "true", "True"),
        "temperature": num(padded[5], float, 0.7),
        "top_p": num(padded[6], float, 0.95),
        "model": padded[7],
        "session": padded[8],
        "failover": padded[9] in ("1", "true", "True"),
    }


def _postprocess(text: str, payload: dict[str, Any]) -> str:
    if payload.get("command_only"):
        return extract_bash_command(text)
    return text


def distributed_generate(prompt: str = "", model: str = "", system: str = "",
                       history: str = "", payload: dict[str, Any] | None = None, **kwargs: Any) -> str:
    """Helper that routes generation to a running distributed node."""
    if payload is not None:
        prompt = payload.get("prompt", prompt)
        model = payload.get("model", model) or model
        system = payload.get("system", system)
        history = payload.get("history", history)
    from distributed_provider import generate as _dist_generate
    return _dist_generate(prompt, model=model, system=system, history=history, **kwargs)


def _generate_cloud(model: str, payload: dict[str, Any], stream_callback: Callable[[str], None] | None = None) -> str:
    """Generate with a cloud provider (no torch import needed).
    
    If stream_callback is provided, it will be called with each token chunk.
    """
    provider = payload.get("provider") or ""

    if model.startswith("distributed/") or provider == "distributed" or model == "distributed":
        from distributed_provider import generate as dist_generate
        name = model.split("/", 1)[1] if model.startswith("distributed/") else model
        if name == "distributed":
            name = ""
        return dist_generate(
            payload.get("prompt", ""),
            model=name,
            system=payload.get("system", ""),
            history=payload.get("history", ""),
        )

    if model.startswith("blockrun/") or provider == "blockrun":
        from blockrun_provider import DEFAULT_MODEL as BR_DEFAULT
        from blockrun_provider import generate as br_generate

        name = model.split("/", 1)[1] if model.startswith("blockrun/") else (model or BR_DEFAULT)
        # blockrun doesn't support streaming yet
        return br_generate(
            payload.get("prompt", ""),
            model=name or BR_DEFAULT,
            system=payload.get("system", ""),
            history=payload.get("history", ""),
        )

    if model.startswith("ollama/") or provider == "ollama":
        if stream_callback:
            from ollama_provider import generate_stream as ollama_stream

            name = model.split("/", 1)[1] if model.startswith("ollama/") else (model or "qwen2.5:1.5b")
            return ollama_stream(
                payload.get("prompt", ""),
                model=name,
                system=payload.get("system", ""),
                history=payload.get("history", ""),
                temperature=payload.get("temperature", 0.7),
                top_p=payload.get("top_p", 0.95),
                max_tokens=payload.get("max_new_tokens", 300),
                callback=stream_callback,
            )
        from ollama_provider import generate as ollama_generate

        name = model.split("/", 1)[1] if model.startswith("ollama/") else (model or "qwen2.5:1.5b")
        return ollama_generate(
            payload.get("prompt", ""),
            model=name,
            system=payload.get("system", ""),
            history=payload.get("history", ""),
            session=payload.get("session", ""),
            temperature=payload.get("temperature", 0.7),
            top_p=payload.get("top_p", 0.95),
            max_tokens=payload.get("max_new_tokens", 300),
        )

    if model.startswith("lmstudio/") or provider == "lmstudio":
        if stream_callback:
            from lmstudio_provider import generate_stream as lms_stream

            name = model.split("/", 1)[1] if model.startswith("lmstudio/") else (model or "qwen2.5-1.5b-instruct")
            return lms_stream(
                payload.get("prompt", ""),
                model=name,
                system=payload.get("system", ""),
                history=payload.get("history", ""),
                temperature=payload.get("temperature", 0.7),
                top_p=payload.get("top_p", 0.95),
                max_tokens=payload.get("max_new_tokens", 300),
                callback=stream_callback,
            )
        from lmstudio_provider import generate as lms_generate

        name = model.split("/", 1)[1] if model.startswith("lmstudio/") else (model or "qwen2.5-1.5b-instruct")
        return lms_generate(
            payload.get("prompt", ""),
            model=name,
            system=payload.get("system", ""),
            history=payload.get("history", ""),
            session=payload.get("session", ""),
            temperature=payload.get("temperature", 0.7),
            top_p=payload.get("top_p", 0.95),
            max_tokens=payload.get("max_new_tokens", 300),
        )

    from opencode_provider import generate as oc_generate

    return oc_generate(
        payload.get("prompt", ""),
        model=model,
        system=payload.get("system", ""),
        history=payload.get("history", ""),
        session=payload.get("session", ""),
    )


def _handle_generate(args: list[str]) -> int:
    if args and args[0].strip().startswith("{"):
        try:
            payload = json.loads(args[0])
        except ValueError as exc:
            print(f"Error: invalid JSON payload: {exc}", file=sys.stderr)
            return 2
        payload = {k: v for k, v in payload.items() if k in PAYLOAD_KEYS}
    else:
        payload = _payload_from_args(args)

    payload.setdefault("max_new_tokens", 150)
    payload.setdefault("temperature", 0.7)
    payload.setdefault("top_p", 0.95)
    model = str(payload.get("model") or "")
    provider = str(payload.get("provider") or "")
    stream = payload.get("stream", False)

    def stream_callback(token: str) -> None:
        print(token, end="", flush=True)

    if (model.startswith("blockrun/") or model.startswith("opencode/") or model.startswith("distributed/") or
        provider in ("blockrun", "opencode", "distributed")):
        try:
            if stream:
                # OpenCode doesn't support streaming in this integration yet
                print(_postprocess(_generate_cloud(model or provider, payload), payload))
            else:
                print(_postprocess(_generate_cloud(model or provider, payload), payload))
            if stream:
                print()
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    # Cloud providers with streaming support
    if (model.startswith("ollama/") or model.startswith("lmstudio/") or
        provider in ("ollama", "lmstudio")):
        try:
            stream_cb = stream_callback if stream else None
            text = _generate_cloud(model or provider, payload, stream_callback=stream_cb)
            if stream:
                print()
            else:
                print(_postprocess(text, payload))
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    # Local provider: try the server/engine, then every discovered free
    # provider in ranked order. The old code only tried OpenCode, so a machine
    # without the CLI had no fallback at all even though BlockRun is keyless.
    try:
        if stream:
            # Local streaming handled by engine
            pass
        print(_postprocess(generate(payload), payload))
        return 0
    except Exception as exc:  # noqa: BLE001
        if not payload.get("failover", True):
            hint = ""
            if "not cached locally" in str(exc) or "not found" in str(exc).lower():
                hint = _model_hint(payload.get("model", "Qwen/Qwen2.5-1.5B-Instruct"))
            print(_actionable_error(str(exc), hint), file=sys.stderr)
            return 1
        return _free_failover(payload, exc)


def _free_failover(payload: dict[str, Any], local_error: Exception) -> int:
    """Try each reachable free provider; no pre-selection by the user needed."""
    import free_ai

    result = free_ai.auto_generate(
        payload.get("prompt", ""),
        system=payload.get("system", ""),
        history=payload.get("history", ""),
    )
    if result["answer"]:
        print(
            f"[failover] local failed ({str(local_error)[:100]}); "
            f"using free {result['provider']} ({result['model']})",
            file=sys.stderr,
        )
        print(_postprocess(result["answer"], payload))
        return 0
    print(f"Error: local model failed ({str(local_error)[:200]})", file=sys.stderr)
    print("No free cloud provider answered. Check `ai free --list --refresh`.", file=sys.stderr)
    for name, error in result["errors"].items():
        print(f"  {name}: {error}", file=sys.stderr)
    return 1


WIFI_USAGE = (
    "usage: ai wifi <command>\n\n"
    "  init --ssid <name> [--ssid <name>] --by <who> [--bssid <mac>]\n"
    "       [--iface <if>] [--note t] [--force]   write the WiFi authorisation\n"
    "  scope show              print the current scope\n"
    "  scan [--iface if]       PASSIVE scan; caches parsed networks\n"
    "  scan --from FILE        parse a saved `iw dev scan` output offline\n"
    "  audit <ssid|bssid>      audit one in-scope access point [--format md|json]\n"
    "  report <file.json>      re-render a saved audit offline\n"
    "  diff <before> [after]   compare two scans; after defaults to the cache\n"
    "  hints <ssid|bssid>      deeper MANUAL checks for an in-scope network\n"
    "  active <action>         explain why active attacks are not implemented\n\n"
    "Passive and scope-gated. Deauth, injection, PMKID capture and key recovery\n"
    "are deliberately absent. Only assess networks you own or are authorised to test."
)


def _wifi_init(rest: list[str]) -> int:
    import wifi_pentest as wp

    networks = _flag_values(rest, "--ssid") + _flag_values(rest, "--bssid")
    try:
        scope = wp.init_scope(
            networks=networks,
            authorised_by=_flag_value(rest, "--by") or _flag_value(rest, "--authorised-by"),
            interfaces=_flag_values(rest, "--iface"),
            note=_flag_value(rest, "--note"),
            force="--force" in rest,
        )
    except FileExistsError as exc:
        print(f"Error: {exc}\nUse --force to replace it deliberately.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"WiFi scope written to {wp.SCOPE_FILE}")
    print(f"  networks: {', '.join(scope.networks)}")
    print(f"  authorised by: {scope.authorised_by}")
    print("\nNext: ai wifi scan")
    return 0


def _wifi_scope(rest: list[str]) -> int:
    import wifi_pentest as wp

    scope = wp.Scope.load()
    if scope is None:
        print(f"No WiFi scope at {wp.SCOPE_FILE}")
        print("Nothing may be audited: ai wifi init --ssid <name> --by <who>")
        return 1
    print(f"file:          {wp.SCOPE_FILE}")
    print(f"networks:      {', '.join(scope.networks)}")
    print(f"interfaces:    {', '.join(scope.interfaces) or '(auto-detect)'}")
    print(f"authorised by: {scope.authorised_by or '(missing)'}")
    print(f"created:       {scope.created}")
    if scope.note:
        print(f"note:          {scope.note}")
    return 0


def _wifi_scan(rest: list[str]) -> int:
    import wifi_pentest as wp

    source = _flag_value(rest, "--from")
    if source:
        from pathlib import Path

        try:
            text = Path(source).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        networks = (wp.parse_iwlist(text) if "ESSID:" in text else wp.parse_iw(text))
    else:
        try:
            timeout = int(_flag_value(rest, "--timeout", "25"))
        except ValueError:
            print("Error: --timeout needs a whole number of seconds", file=sys.stderr)
            return 2
        try:
            text = wp.passive_scan(_flag_value(rest, "--iface"), timeout=timeout)
        except (RuntimeError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        networks = wp.parse_iw(text)
    cache = wp.save_scan(networks)
    scope = wp.Scope.load()
    print(f"{len(networks)} network(s) seen; cached to {cache}")
    for network in networks:
        allowed, _reason = wp.check_scope(network.identifier(), scope)
        allowed_bssid, _ = wp.check_scope(network.bssid, scope)
        mark = "IN SCOPE" if allowed or allowed_bssid else "not in scope"
        signal = f"{network.signal:.0f}" if network.signal is not None else "?"
        print(
            f"  {network.bssid}  {network.ssid or '(hidden)':<24} "
            f"{network.security:<6} ch={network.channel or '?':<3} "
            f"{signal:>4} dBm  {mark}"
        )
    return 0


def _wifi_find(identifier: str) -> "wifi_pentest.Network | None":
    import wifi_pentest as wp

    target = wp._normalise(identifier).casefold()
    for network in wp.load_scan():
        if target in (wp._normalise(network.ssid).casefold(),
                      wp._normalise(network.bssid).casefold()):
            return network
    return None


def _wifi_audit(rest: list[str]) -> int:
    import wifi_pentest as wp

    if not rest or rest[0].startswith("--"):
        print("usage: ai wifi audit <ssid|bssid> [--format text|markdown|json]",
              file=sys.stderr)
        return 2
    network = _wifi_find(rest[0])
    if network is None:
        print("No cached network matches. Run `ai wifi scan` first.", file=sys.stderr)
        return 1
    try:
        report = wp.audit(network, wp.Scope.load())
    except wp.ScopeError as exc:
        hint = _scope_hint(network.ssid or network.bssid)
        print(_actionable_error(f"REFUSED: {exc}", hint), file=sys.stderr)
        return 3
    fmt = _flag_value(rest, "--format", "text")
    if fmt == "json":
        print(json.dumps(report, indent=2, ensure_ascii=False))
    elif fmt in ("markdown", "md"):
        print(wp.render_markdown(report))
    else:
        print(wp.render(report))
        if not report["findings"]:
            print()
            scope = wp.Scope.load()
            iface = scope.interfaces[0] if scope and scope.interfaces else ""
            print(wp.hints(network, iface))
    return 0 if report["worst"] in ("none", "info", "low", "medium") else 1


def _wifi_report(rest: list[str]) -> int:
    import json
    from pathlib import Path

    import wifi_pentest as wp

    if not rest:
        print("usage: ai wifi report <file.json> [--format text|markdown]", file=sys.stderr)
        return 2
    try:
        report = json.loads(Path(rest[0]).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(wp.render_markdown(report) if _flag_value(rest, "--format", "markdown") == "markdown"
          else wp.render(report))
    return 0


def _wifi_diff(rest: list[str]) -> int:
    """ai wifi diff <before> [after] — did the change actually land?"""
    import wifi_pentest as wp

    files = [arg for arg in rest if not arg.startswith("--")]
    if not files:
        print("usage: ai wifi diff <before.json|scan.txt> [after.json|scan.txt]",
              file=sys.stderr)
        print("With one file, the cached last scan is the 'after' side.", file=sys.stderr)
        return 2
    try:
        before = wp.load_scan_file(files[0])
        after = wp.load_scan_file(files[1]) if len(files) > 1 else wp.load_scan()
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if not after:
        print("No cached scan to compare against: run `ai wifi scan` "
              "or pass a second file.", file=sys.stderr)
        return 1
    result = wp.diff_scans(before, after)
    if "--json" in rest:
        print(json.dumps(result, indent=2))
    else:
        print(wp.render_diff(result))
    return 0


def _wifi_hints(rest: list[str]) -> int:
    import wifi_pentest as wp

    network = _wifi_find(rest[0]) if rest else None
    if network is None:
        print("No cached network matches. Run `ai wifi scan` first.", file=sys.stderr)
        return 1
    scope = wp.Scope.load()
    allowed, reason = wp.check_scope(network.identifier(), scope)
    if not allowed:
        allowed, reason = wp.check_scope(network.bssid, scope)
    if not allowed:
        print(f"REFUSED: {reason}", file=sys.stderr)
        return 3
    iface = scope.interfaces[0] if scope and scope.interfaces else ""
    print(wp.hints(network, iface))
    return 0


def cmd_wifi(argv: list[str]) -> int:
    """ai wifi — passive, authorised WiFi configuration assessment."""
    sub = argv[0] if argv else "help"
    rest = argv[1:]
    if sub in ("help", "-h", "--help"):
        print(WIFI_USAGE)
        return 0
    if sub == "init":
        return _wifi_init(rest)
    if sub == "scope":
        return _wifi_scope(rest)
    if sub == "scan":
        return _wifi_scan(rest)
    if sub == "audit":
        return _wifi_audit(rest)
    if sub == "report":
        return _wifi_report(rest)
    if sub == "diff":
        return _wifi_diff(rest)
    if sub == "hints":
        return _wifi_hints(rest)
    if sub == "active":
        import wifi_pentest as wp

        print(wp.active_refusal(" ".join(rest) or "active attack"))
        return 0
    print(f"unknown wifi subcommand: {sub} (try: ai wifi help)", file=sys.stderr)
    return 2


def cmd_tools(argv: list[str]) -> int:
    """ai tools [query] — search the curated Linux command catalogue."""
    import linux_guides
    import linux_kb

    query = " ".join(argv)
    if query:
        entries = [
            entry for entry in linux_kb.retrieve_relevant(query, top_n=20)
        ]
        if not entries:
            # A silent zero looks like a broken search; say what to try next.
            print(f"No catalogue match for '{query}'.")
            print("Try a shorter or more generic keyword, or browse: ai tools")
            return 0
        print(f"Commands matching '{query}' ({len(entries)}):")
        for name, category, purpose, flags, example, _tags in entries:
            print(f"  {name:<14} {purpose}")
        guides = linux_guides.search(query)
        if guides:
            print("With an expert guide: " + ", ".join(guides))
        return 0

    counts: dict[str, int] = {}
    for _name, category, *_rest in linux_kb.COMMANDS:
        counts[category] = counts.get(category, 0) + 1
    print(f"{linux_kb.command_count()} curated Linux commands "
          f"({len(linux_guides.GUIDES)} expert guides, "
          f"{len(linux_guides.PLAYBOOKS)} task playbooks)")
    for category, label in linux_kb.CATEGORY_LABELS.items():
        print(f"  {label:<26} {counts.get(category, 0):>3}")
    print("\nUse `ai tools <query>` to search, `ai tool <name>` for guidance.")
    return 0


def cmd_tool(argv: list[str]) -> int:
    """ai tool <name> — expert guidance for one Linux tool."""
    import linux_guides
    import linux_kb

    if not argv:
        print("usage: ai tool <command>", file=sys.stderr)
        return 2
    name = argv[0].strip().lower()
    print(linux_guides.format_guide(name))
    matches = [e for e in linux_kb.COMMANDS if e[0] == name]
    if matches:
        _n, category, purpose, flags, example, _tags = matches[0]
        print(f"\nCatalogue: {linux_kb.CATEGORY_LABELS.get(category, category)}")
        print(f"Purpose:   {purpose}")
        print(f"Flags:     {flags}")
        print(f"Example:   {example}")
    return 0


def cmd_free(argv: list[str]) -> int:
    """ai free [--list] [--refresh] [question].

    With a question, discover and use the best free provider automatically.
    Without one (or with --list), show what discovery currently sees.
    """
    import free_ai

    refresh = "--refresh" in argv
    list_only = "--list" in argv or "--discover" in argv
    prompt = " ".join(a for a in argv if not a.startswith("--"))

    if list_only or not prompt:
        print(free_ai.format_discovery(free_ai.discover(refresh=refresh)))
        return 0

    system = os.environ.get("AI_SYSTEM", "")
    result = free_ai.auto_generate(prompt, system=system, refresh=refresh)
    if not result["answer"]:
        print("No free provider answered. Try `ai free --list --refresh`.", file=sys.stderr)
        for name, error in result["errors"].items():
            print(f"  {name}: {error}", file=sys.stderr)
        return 1
    print(result["answer"])
    print(
        f"[served by: {result['provider']} / {result['model']}] tried={result['tried']}",
        file=sys.stderr,
    )
    return 0


def cmd_config(argv: list[str]) -> int:
    import ai_config

    action = argv[0] if argv else "show"
    key = argv[1] if len(argv) > 1 else ""
    value = argv[2] if len(argv) > 2 else None
    cfg = ai_config.load_config()

    if action in ("show", "list"):
        print(json.dumps(cfg, indent=2, ensure_ascii=False))
    elif action == "get":
        if key not in ai_config.DEFAULTS:
            print(f"Unknown key: {key}", file=sys.stderr)
            return 1
        print(cfg.get(key, ""))
    elif action == "set":
        if value is None or key not in ai_config.DEFAULTS:
            print(
                "Usage: ai config set <key> <value>\nKeys: " + ", ".join(ai_config.DEFAULTS),
                file=sys.stderr,
            )
            return 1
        default = ai_config.DEFAULTS[key]
        if isinstance(default, bool):
            cfg[key] = value.lower() in ("1", "true", "yes", "on")
        elif isinstance(default, int):
            try:
                cfg[key] = int(value)
            except ValueError:
                print(f"Error: {key} must be an integer", file=sys.stderr)
                return 1
        elif isinstance(default, float):
            try:
                cfg[key] = float(value)
            except ValueError:
                print(f"Error: {key} must be a number", file=sys.stderr)
                return 1
        else:
            cfg[key] = value
        print("Saved:", ai_config.save_config(cfg))
    elif action == "path":
        print(ai_config.DEFAULT_PATH)
    elif action in ("reset", "init"):
        print(("Reset: " if action == "reset" else "Created: ") + ai_config.init_config())
    else:
        print("Usage: ai config [show|get|set|path|reset|init]", file=sys.stderr)
        return 1
    return 0


def cmd_explain(argv: list[str]) -> int:
    topic = argv[0] if argv else ""
    if not topic:
        print("Usage: ai explain <command>", file=sys.stderr)
        return 1
    from linux_kb import retrieve_relevant

    matches = retrieve_relevant(topic, top_n=3)
    kb_text = "\n".join(
        f"- {m[0]} ({m[1]}): {m[2]}; flags: {m[3]}; e.g. {m[4]}" for m in matches
    ) or "no KB match"
    prompt = (
        f"Explain the Linux command '{topic}' concisely: what it does, key flags, "
        f"one example. Use this reference if relevant:\n{kb_text}"
    )
    # Follow the configured provider and model instead of hardcoding both: a
    # user who picked a different model should not get a surprise download, and
    # AI_OFFLINE must keep its promise of "no network".
    from ai_config import load_config

    config = load_config()
    model = str(config.get("model") or "")
    provider = str(config.get("provider") or "local")
    offline = os.environ.get("AI_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on")

    if provider in ("opencode", "blockrun") and not offline:
        try:
            print(_generate_cloud(model, {"prompt": prompt}))
            return 0
        except Exception:  # noqa: BLE001 - fall back to the local model
            pass

    try:
        from ai_engine import batch_generate

        local_model = model if model and provider == "local" else "Qwen/Qwen2.5-1.5B-Instruct"
        print(batch_generate(local_model, prompt, 200, 0.3, 0.95))
        return 0
    except SystemExit as exc:
        # The engine prints its own reason (e.g. "not cached locally") and exits.
        code = exc.code if isinstance(exc.code, int) else 1
        return code or 1
    except Exception as exc:  # noqa: BLE001
        hint = _model_hint(local_model)
        print(_actionable_error(str(exc), hint), file=sys.stderr)
        return 1


def cmd_memory(argv: list[str]) -> int:
    import memory as mem

    action = argv[0] if argv else "list"
    text = argv[1] if len(argv) > 1 else ""
    if action in ("add", "remember"):
        if not text:
            print("Usage: ai memory add <text>", file=sys.stderr)
            return 1
        entry = mem.add(text)
        print(f"Remembered [{entry['id']}]: {entry['text']}")
    elif action in ("list", "ls"):
        items = mem.list_memories()
        if not items:
            print("No memories yet.")
        for it in items:
            print(f"[{it['id']}] {it['text']}")
    elif action == "search":
        for it in mem.search(text or "", top_n=10):
            print(f"[{it['id']}] {it['text']}")
    elif action == "clear":
        print("Cleared" if mem.clear() else "Nothing to clear")
    else:
        print("Usage: ai memory [add|list|search|clear] [text]", file=sys.stderr)
        return 1
    return 0


def cmd_plugins(argv: list[str]) -> int:
    import plugins as plug

    action = argv[0] if argv else "list"
    if action in ("list", "ls"):
        items = plug.list_plugins()
        if not items:
            print("No plugins. Add executables to ~/.ai-cli/tools/")
        for item in items:
            status = " [DISABLED]" if not item.get("enabled", True) else ""
            err = f" ({item['error']})" if item.get("error") else ""
            print(f"  {item['name']} {item['args']}: {item['desc']}{status}{err}")
            if item.get("version") and item["version"] != "0.0.0":
                print(f"    version: {item['version']}")
        return 0
    if action == "run":
        name = argv[1] if len(argv) > 1 else ""
        out, code = plug.run_plugin(name, argv[2:])
        print(out)
        return code
    if action == "install":
        if len(argv) < 2:
            print("Usage: ai plugins install <path-to-plugin-dir> [--force]", file=sys.stderr)
            return 2
        force = "--force" in argv
        source = Path(argv[1]).expanduser()
        try:
            dest = plug.install_plugin(source, force=force)
        except FileExistsError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except (ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"Installed plugin to {dest}")
        return 0
    if action in ("remove", "uninstall", "rm"):
        if len(argv) < 2:
            print("Usage: ai plugins remove <name>", file=sys.stderr)
            return 2
        ok = plug.uninstall_plugin(argv[1])
        print("Removed." if ok else f"No such plugin: {argv[1]}")
        return 0 if ok else 1
    print("Usage: ai plugins [list|run|install|remove] [name] [args...]", file=sys.stderr)
    return 1


def cmd_perms(argv: list[str]) -> int:
    import permissions as perms

    action = argv[0] if argv else "list"
    path = argv[1] if len(argv) > 1 else ""
    kind = argv[2] if len(argv) > 2 else "read"
    if action in ("list", "ls"):
        print(json.dumps(perms.list_permissions(), indent=2, ensure_ascii=False))
    elif action == "grant":
        if not path:
            print("Usage: ai grant <path> [read|write|all]", file=sys.stderr)
            return 1
        print(json.dumps(perms.grant(path, kind), indent=2, ensure_ascii=False))
    elif action == "revoke":
        if not path:
            print("Usage: ai revoke <path>", file=sys.stderr)
            return 1
        print(json.dumps(perms.revoke(path), indent=2, ensure_ascii=False))
    elif action == "system":
        print(json.dumps(perms.grant_system(), indent=2, ensure_ascii=False))
    elif action == "check":
        print("granted" if perms.is_granted(path, kind) else "not granted")
        print("os_access:" + str(perms.os_access(path)))
    else:
        print("Usage: ai perms [list|grant|revoke|system|check] [path] [kind]", file=sys.stderr)
        return 1
    return 0


def cmd_recover(command: str, argv: list[str]) -> int:
    import recover as rec

    def arg(index: int) -> str | None:
        return argv[index] if len(argv) > index and argv[index] else None

    def as_int(index: int, default: int | None = None) -> int | None:
        value = arg(index)
        try:
            return int(value) if value is not None else default
        except ValueError:
            return default

    try:
        if command in ("protect", "backup"):
            path = arg(0)
            if not path:
                print(f"Usage: ai {command} <path> [--keep N]", file=sys.stderr)
                return 1
            print(json.dumps(rec.protect(path, keep=as_int(1)), indent=2, ensure_ascii=False))
        elif command == "recover":
            path = arg(0)
            if not path:
                print("Usage: ai recover <path> [version]", file=sys.stderr)
                return 1
            print(json.dumps(rec.recover(path, as_int(1)), indent=2, ensure_ascii=False))
        elif command == "verify":
            print(json.dumps(rec.verify(arg(0) or ""), indent=2, ensure_ascii=False))
        elif command == "salvage":
            if not (src := arg(0)) or not (dst := arg(1)):
                print("Usage: ai salvage <src> <dst>", file=sys.stderr)
                return 1
            print(json.dumps(rec.salvage(src, dst), indent=2, ensure_ascii=False))
        elif command == "backups":
            print(json.dumps(rec.list_backups(cast(str, arg(0))), indent=2, ensure_ascii=False))
        elif command == "verify-all":
            print(json.dumps(rec.verify_all(arg(0) or "."), indent=2, ensure_ascii=False))
        elif command == "protect-smart":
            print(json.dumps(rec.protect_smart(arg(0) or "."), indent=2, ensure_ascii=False))
        elif command == "recover-all":
            print(json.dumps(rec.recover_all(arg(0) or "."), indent=2, ensure_ascii=False))
        elif command == "backups-prune":
            print(json.dumps(rec.backups_prune(arg(0) or ".", keep=cast(int, as_int(1, 10))), indent=2, ensure_ascii=False))
        elif command == "backups-gc":
            print(json.dumps(rec.backups_gc(cast(str, arg(0)), keep=cast(int, as_int(1, 10))), indent=2, ensure_ascii=False))
        elif command == "backups-diff":
            path = arg(0)
            if not path:
                print("Usage: ai backups-diff <path> [left] [right]", file=sys.stderr)
                return 1
            print(json.dumps(rec.backups_diff(path, left=arg(1), right=arg(2) or "current"), indent=2, ensure_ascii=False))
        elif command == "recover-report":
            print(json.dumps(rec.recover_report(arg(0), limit=as_int(1)), indent=2, ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_recover_advanced(command: str, argv: list[str]) -> int:
    import recover_advanced as ra

    def arg(index: int) -> str | None:
        return argv[index] if len(argv) > index and argv[index] else None

    try:
        if command == "reconstruct":
            ai_inpaint = len(argv) > 2 and argv[2] == "ai"
            print(json.dumps(ra.reconstruct(cast(str, arg(0)), cast(str, arg(1)), ai_inpaint=ai_inpaint), indent=2, ensure_ascii=False))
        elif command == "protect-hard":
            keep = int(argv[1]) if arg(1) else None
            print(json.dumps(ra.protect_hardlinked(cast(str, arg(0)), keep=keep), indent=2, ensure_ascii=False))
        elif command == "checkpoint":
            ra.checkpoint(json.loads(arg(0) or "{}"), checkpoint_file=arg(1))
            print("checkpoint saved")
        elif command == "checkpoint-load":
            print(json.dumps(ra.load_checkpoint(checkpoint_file=arg(0)) or {}, indent=2, ensure_ascii=False))
        elif command == "checkpoint-clear":
            ra.clear_checkpoint(checkpoint_file=arg(0))
            print("checkpoint cleared")
        elif command == "encrypt":
            src, pwd = arg(0), arg(1)
            if not src or not pwd:
                print("Usage: ai encrypt-backup <src> <password> [dst]", file=sys.stderr)
                return 1
            print(json.dumps(ra.encrypt_backup(src, pwd, arg(2)), indent=2))
        elif command == "decrypt":
            src, pwd = arg(0), arg(1)
            if not src or not pwd:
                print("Usage: ai decrypt-backup <src> <password> [dst]", file=sys.stderr)
                return 1
            print(json.dumps(ra.decrypt_backup(src, pwd, cast(str, arg(2))), indent=2))
        elif command == "recover-test":
            full = "--full" in argv
            targets = [a for a in argv if a != "--full"]
            target = targets[0] if targets else "."
            if full:
                import recover_full_test

                result = recover_full_test.recover_full_test(target)
                print(json.dumps(result, indent=2, ensure_ascii=False))
                return 0 if result.get("ok") else 1
            result = ra.recover_self_test(target)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result.get("ok", True) else 1
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


def _skills_match(rest: list[str]) -> int:
    """`ai skills match <task>` — rank skills and show why each scored as it did.

    The score is printed because "why did it pick that one" is the question a
    wrong match provokes, and a bare name list cannot answer it.
    """
    import skills as sk

    hits = sk.match_report(" ".join(rest), limit=3)
    if not hits:
        print("No matching skills.")
        return 1
    for score, skill in hits:
        print(f"{skill.name}  ({score:.2f})\n    {skill.short}")
    return 0


def _handle_skills(args: list[str]) -> int:
    """ai skills <list|show|run|install|remove|dir|match> [args]"""
    import skills as sk

    sub = args[0] if args else "list"
    rest = args[1:]

    if sub == "list":
        found = sk.discover()
        if not found:
            print(f"No skills found. Looked in: {', '.join(str(d) for d in sk.skill_dirs())}")
            return 0
        width = max(len(name) for name in found)
        for name in sorted(found):
            skill = found[name]
            blocked = skill.constraints()
            flag = f"  [unavailable: {', '.join(blocked)}]" if blocked else ""
            origin = "builtin" if skill.path.parent == sk.BUILTIN_DIR else "user"
            print(f"{name:<{width}}  {skill.short}{flag}  ({origin})")
        return 0

    if sub in ("show", "cat", "run"):
        if not rest:
            print(f"usage: ai skills {sub} <name>", file=sys.stderr)
            return 2
        found_skill = sk.get(rest[0])
        if not found_skill:
            print(f"No such skill: {rest[0]} (see ai skills list)", file=sys.stderr)
            return 1
        print(found_skill.render())
        return 0

    if sub == "match":
        return _skills_match(rest)

    if sub == "install":
        if not rest:
            print("usage: ai skills install <path-to-skill-dir> [--force]", file=sys.stderr)
            return 2
        force = "--force" in rest
        source = Path(rest[0]).expanduser()
        try:
            dest = sk.install(source, force=force)
        except FileExistsError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except (ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"Installed skill to {dest}")
        return 0

    if sub in ("remove", "uninstall", "rm"):
        if not rest:
            print("usage: ai skills remove <name>", file=sys.stderr)
            return 2
        try:
            ok = sk.uninstall(rest[0])
        except PermissionError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print("Removed." if ok else f"No such skill: {rest[0]}")
        return 0 if ok else 1

    if sub in ("dir", "dirs", "path"):
        for directory in sk.skill_dirs():
            mark = "*" if directory.is_dir() else " "
            print(f"{mark} {directory}")
        return 0

    if sub == "dirs-raw":
        # Machine-readable list of skill directories (for cache fingerprinting).
        for directory in sk.skill_dirs():
            print(directory)
        return 0

    if sub == "system":
        # Print only the catalogue — used by the launcher to build prompts.
        print(sk.catalogue())
        return 0

    print(f"unknown skills subcommand: {sub}", file=sys.stderr)
    return 2


PENTEST_USAGE = (
    "usage: ai pentest <command>\n\n"
    "  init --host <h> [--host <h>] --by <who> [--exclude <h>] [--ports p,p]\n"
    "        write the authorisation scope (~/.ai-cli/pentest-scope.json)\n"
    "  scope show          print the current scope\n"
    "  targets <cidr>      list the hosts a target expands to (no packets sent)\n"
    "  run <target>        first-pass assessment of one host\n"
    "  scan <cidr>         assess every in-scope host in a range\n"
    "  report <file.json>  re-render a saved JSON report\n"
    "  diff <old.json> <new.json>   what was fixed / added / changed\n"
    "  hints <target>      deeper scans to run yourself (nmap/nuclei/nikto)\n"
    "  skill               print the pentest playbook for the model\n\n"
    "run/scan options:\n"
    "  --advanced          cookies, CORS, CSP, HSTS, methods, backups, DNS, TLS crypto\n"
    "  --auth-file FILE    headers to send ('Cookie: ...' per line), for logged-in pages\n"
    "  --format F          text | json | markdown | html | sarif\n"
    "  --output FILE       save the report instead of printing it (one file per host)\n"
    "  --ports 80,443      ports to scan\n"
    "  --concurrency N     parallel connects (1-64, default 16)\n"
    "  --delay S           pause between scan phases, for polite scanning\n"
    "  --fail-on LEVEL     exit 1 when a finding reaches LEVEL (default: high)\n"
    "  --no-summary        skip the aggregate table after a range scan\n"
    "  --audit             log the scan to ~/.ai-cli/audit.jsonl\n"
    "  --verbose           show evidence and fixes\n\n"
    "Targets may be a host, host:port, URL, CIDR, or 10.0.0.5-10.0.0.9.\n"
    "Only systems you own or have written permission to test. Out-of-scope\n"
    "targets are refused before any packet is sent."
)


def _flag_value(args: list[str], flag: str, default: str = "") -> str:
    """Value after ``flag``, or ``default``. First occurrence wins."""
    if flag in args:
        index = args.index(flag)
        if index + 1 < len(args):
            return args[index + 1]
    return default


def _flag_values(args: list[str], flag: str) -> list[str]:
    return [args[i + 1] for i, token in enumerate(args) if token == flag and i + 1 < len(args)]


def _parse_ports(raw: str) -> list[int]:
    return [int(p) for p in raw.split(",") if p.strip().isdigit()] if raw else []


def _pentest_init(rest: list[str]) -> int:
    import pentest as pt

    hosts = _flag_values(rest, "--host") or _flag_values(rest, "--target")
    try:
        scope = pt.init_scope(
            hosts=hosts,
            authorised_by=_flag_value(rest, "--by") or _flag_value(rest, "--authorised-by"),
            ports=_parse_ports(_flag_value(rest, "--ports")),
            note=_flag_value(rest, "--note"),
            force="--force" in rest,
            exclude=_flag_values(rest, "--exclude"),
        )
    except FileExistsError as exc:
        print(f"Error: {exc}\nUse --force to replace it deliberately.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"Scope written to {pt.SCOPE_FILE}")
    print(f"  hosts: {', '.join(scope.hosts)}")
    print(f"  ports: {', '.join(str(p) for p in scope.ports) or 'default set'}")
    print(f"  authorised by: {scope.authorised_by}")
    print("\nNow: ai pentest run " + scope.hosts[0])
    return 0


def _pentest_scope(rest: list[str]) -> int:
    import pentest as pt

    scope = pt.Scope.load()
    if scope is None:
        print(f"No scope file at {pt.SCOPE_FILE}")
        print("Nothing may be scanned until one exists: "
              "ai pentest init --host <h> --by <who>")
        return 1
    print(f"file:          {pt.SCOPE_FILE}")
    print(f"hosts:         {', '.join(scope.hosts)}")
    print(f"exclude:       {', '.join(scope.exclude) or '(none)'}")
    print(f"ports:         {', '.join(str(p) for p in scope.ports) or 'default set'}")
    print(f"authorised by: {scope.authorised_by or '(missing)'}")
    print(f"created:       {scope.created}")
    if scope.note:
        print(f"note:          {scope.note}")
    if not scope.authorised_by:
        print("\nWarning: no authorisation recorded. Re-run init with --by.")
    return 0


_PENTEST_VALUE_FLAGS = (
    "--ports", "--timeout", "--format", "--output", "--concurrency", "--delay",
    "--fail-on", "--auth-file",
)


def _target_from_args(rest: list[str]) -> str:
    skip = {_flag_value(rest, flag) for flag in _PENTEST_VALUE_FLAGS}
    positional = [a for a in rest if not a.startswith("-") and a and a not in skip]
    return positional[0] if positional else ""


def _pentest_scan_args(rest: list[str]) -> dict[str, Any]:
    """Translate CLI flags into run() keyword arguments."""
    try:
        timeout = float(_flag_value(rest, "--timeout", "2"))
    except ValueError:
        timeout = 2.0
    try:
        concurrency = int(_flag_value(rest, "--concurrency", "16"))
    except ValueError:
        concurrency = 16
    try:
        delay = float(_flag_value(rest, "--delay", "0"))
    except ValueError:
        delay = 0.0
    return {
        "ports": _parse_ports(_flag_value(rest, "--ports")) or None,
        "timeout": timeout,
        "concurrency": concurrency,
        "delay": delay,
        "advanced": "--advanced" in rest,
        "audit": "--audit" in rest,
        "progress": lambda msg: print(f"  ... {msg}", file=sys.stderr),
    }


def _refuse_message(exc: Exception, target: str) -> int:
    import pentest as pt

    print(f"REFUSED: {exc}", file=sys.stderr)
    host, _ = pt.resolve_target(target)
    print("\nWrite the authorisation first:", file=sys.stderr)
    print(f"  ai pentest init --host {host} --by 'Your Name (why you may test this)'",
          file=sys.stderr)
    return 3


def _format_report(report: Any, fmt: str, verbose: bool) -> str:
    import pentest as pt

    if fmt == "json":
        return pt.render_json(report)
    if fmt == "markdown" or fmt == "md":
        return pt.render_markdown(report)
    if fmt == "html":
        return pt.render_html(report)
    if fmt == "sarif":
        return pt.render_sarif(report)
    return pt.render(report, verbose=verbose)


_FAIL_ON_RANK = {"none": 0, "info": 1, "low": 2, "medium": 3, "high": 4, "critical": 5}
_SEVERITY_RANK = {"info": 1, "low": 2, "medium": 3, "high": 4, "critical": 5}


def _worst_rank(report: Any) -> int:
    return max((_SEVERITY_RANK.get(f.severity, 0) for f in report.findings), default=0)


def _report_path(base: Path, index: int, total: int, report: Any) -> Path:
    """One file per host when a range is scanned.

    A single ``--output out.json`` over a /24 used to write the same file 254
    times, so the report kept only the last host — silent data loss on exactly
    the scans that take longest to produce.
    """
    if total == 1:
        return base
    _target = str(report.target)
    _is_ip = all(c.isdigit() or c == "." for c in _target) and "." in _target
    safe = "".join(
        ch if (ch.isalnum() or ch == "-" or (ch == "." and _is_ip)) else "_"
        for ch in _target
    )
    suffix = base.suffix or ".txt"
    stem = base.name[: -len(base.suffix)] if base.suffix else base.name
    return base.with_name(f"{stem}-{index:02d}-{safe}{suffix}")


def _pentest_run(rest: list[str], many: bool = False) -> int:
    import pentest as pt

    target = _target_from_args(rest)
    if not target:
        verb = "scan" if many else "run"
        print(f"usage: ai pentest {verb} <target> [--advanced] [--format F] [--output F]",
              file=sys.stderr)
        return 2
    fmt = _flag_value(rest, "--format", "text")
    if "--json" in rest and fmt == "text":
        fmt = "json"
    fail_on = _flag_value(rest, "--fail-on", "high").lower()
    if fail_on not in _FAIL_ON_RANK:
        print(f"Error: --fail-on must be one of {', '.join(_FAIL_ON_RANK)}", file=sys.stderr)
        return 2
    if not _pentest_load_auth(rest):
        return 2
    try:
        if many:
            reports = pt.run_many(target, **_pentest_scan_args(rest))
        else:
            reports = [pt.run(target, **_pentest_scan_args(rest))]
    except pt.ScopeError as exc:
        return _refuse_message(exc, target)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    finally:
        # The headers are for this scan only. Leaving them installed would
        # silently authenticate the next command in the same process.
        pt.set_auth(None)

    _pentest_emit(reports, rest, fmt, many)
    if fail_on == "none":
        # Explicitly "never fail the build": the rank of 'none' is 0 and every
        # finding is >= 0, so this case needs its own exit rather than a compare.
        return 0
    threshold = _FAIL_ON_RANK[fail_on]
    return 1 if any(_worst_rank(report) >= threshold for report in reports) else 0


def _pentest_load_auth(rest: list[str]) -> bool:
    """Install headers from ``--auth-file``. False means the flag was bad."""
    import pentest as pt

    path = _flag_value(rest, "--auth-file")
    if not path:
        return True
    try:
        headers = pt.load_auth_file(path)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return False
    pt.set_auth(headers, path)
    for warning in pt.auth_warnings():
        print(f"Warning: {warning}", file=sys.stderr)
    print(f"Authenticated scan: {len(headers)} header(s) from {path}", file=sys.stderr)
    return True


def _pentest_emit(reports: list[Any], rest: list[str], fmt: str, many: bool) -> None:
    """Print or save the reports, plus the aggregate table for a range scan."""
    import pentest as pt

    output = _flag_value(rest, "--output")
    verbose = "--verbose" in rest
    if not output:
        if fmt == "json" and len(reports) > 1:
            # Per-host JSON printed back to back is not a JSON document, so
            # `| jq` failed on the second host. One wrapper keeps it parseable.
            print(pt.render_json_many(reports))
            return
        for report in reports:
            print(_format_report(report, fmt, verbose))
            if not report.findings and fmt == "text":
                print()
                host, scheme = pt.resolve_target(report.target)
                print(pt.external_scanner_hint(host, report.open_ports, scheme))
        if len(reports) > 1 and fmt == "text" and "--no-summary" not in rest:
            print()
            print(pt.render_summary(reports))
        return

    from pathlib import Path

    base = Path(output)
    written = []
    for index, report in enumerate(reports, 1):
        path = _report_path(base, index, len(reports), report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_format_report(report, fmt, verbose), encoding="utf-8")
        written.append(path)
        print(f"Saved {fmt} report for {report.target} to {path}")
    if len(reports) > 1:
        summary_path = base.parent / f"{base.stem}-summary.json"
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(pt.render_json_many(reports), encoding="utf-8")
        print(f"Saved range summary ({len(written)} hosts) to {summary_path}")


def _pentest_report(rest: list[str]) -> int:
    """Re-render a saved JSON report without rescanning the host."""
    import json
    from pathlib import Path

    import pentest as pt

    if not rest:
        print("usage: ai pentest report <file.json> [--format html|markdown|sarif|text]",
              file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(rest[0]).read_text(encoding="utf-8"))
        report = pt.report_from_dict(data)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(_format_report(report, _flag_value(rest, "--format", "markdown"), False))
    return 0


def _pentest_diff(rest: list[str]) -> int:
    import json
    from pathlib import Path

    import pentest as pt

    if len(rest) < 2:
        print("usage: ai pentest diff <before.json> <after.json> [--format text|json|markdown]",
              file=sys.stderr)
        return 2
    try:
        before = pt.report_from_dict(json.loads(Path(rest[0]).read_text(encoding="utf-8")))
        after = pt.report_from_dict(json.loads(Path(rest[1]).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    result = pt.diff_reports(before, after)
    fmt = _flag_value(rest, "--format", "text")
    if fmt == "markdown":
        print(f"# Re-test diff: {result['before']} → {result['after']}\n")
        print(f"Risk: {result['before_risk']} → {result['after_risk']}\n")
        print(f"## Fixed ({len(result['removed'])})\n")
        print("\n".join(f"- {f.line()}" for f in result["removed"]) or "- (none)")
        print(f"\n## New ({len(result['added'])})\n")
        print("\n".join(f"- {f.line()}" for f in result["added"]) or "- (none)")
    else:
        print(pt.render_diff(result, fmt))
    # Exit 0 means the re-test improved or held; new findings are a 1.
    return 1 if result["added"] else 0


def _pentest_targets(rest: list[str]) -> int:
    """Show what a target expands to — sends no packets, but still checks scope."""
    import pentest as pt

    if not rest:
        print("usage: ai pentest targets <cidr|range|host>", file=sys.stderr)
        return 2
    try:
        hosts = pt.expand_targets(rest[0], pt.Scope.load())
    except pt.ScopeError as exc:
        return _refuse_message(exc, rest[0])
    print(f"{len(hosts)} in-scope host(s):")
    for host, _scheme in hosts:
        print(f"  {host}")
    return 0


def _pentest_hints(rest: list[str]) -> int:
    import pentest as pt

    if not rest:
        print("usage: ai pentest hints <target>", file=sys.stderr)
        return 2
    spec = pt.parse_target(rest[0])
    allowed, reason = pt.check_scope(spec.host, pt.Scope.load())
    if not allowed:
        print(f"REFUSED: {reason}", file=sys.stderr)
        return 3
    print(pt.external_scanner_hint(spec.host, scheme=spec.scheme, port=spec.port))
    return 0


def _pentest_skill() -> int:
    import skills as sk

    skill = sk.get("pentest")
    if not skill:
        print("pentest skill not found", file=sys.stderr)
        return 1
    print(skill.render())
    return 0


def cmd_pentest(argv: list[str]) -> int:
    """ai pentest <init|scope|run|hints|skill> [args]

    The scope gate lives in pentest.py and is not bypassable from here: there
    is no --force for a scan, no --yes, and no way to pass a target that the
    scope file does not cover. That is the whole point of the command.
    """
    sub = argv[0] if argv else "help"
    rest = argv[1:]

    if sub in ("help", "-h", "--help"):
        print(PENTEST_USAGE)
        return 0
    if sub == "init":
        return _pentest_init(rest)
    if sub == "scope":
        return _pentest_scope(rest)
    if sub in ("run", "scan"):
        return _pentest_run(rest, many=(sub == "scan"))
    if sub == "targets":
        return _pentest_targets(rest)
    if sub == "report":
        return _pentest_report(rest)
    if sub == "diff":
        return _pentest_diff(rest)
    if sub == "hints":
        return _pentest_hints(rest)
    if sub == "skill":
        return _pentest_skill()
    print(f"unknown pentest subcommand: {sub} (try: ai pentest help)", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("Usage: ai_helper.py <command> [args]", file=sys.stderr)
        return 2

    command, rest = args[0], args[1:]

    # Shared safety gate for `ai agent` and `ai linux`: the same permission
    # policy, dangerous-command confirmation and audit trail as autopilot.
    if command == "guard":
        import audit
        from autopilot import evaluate

        cmd = sys.argv[2] if len(sys.argv) > 2 else ""
        assume_yes = len(sys.argv) > 3 and sys.argv[3] == "1"
        source = sys.argv[4] if len(sys.argv) > 4 else "agent"

        decision = evaluate(cmd, assume_yes=assume_yes)
        if not decision.allowed:
            reason = decision.reason
            audit.record("blocked", cmd, ok=False, meta={"reason": reason, "source": source})
            print(f"blocked: {reason}", file=sys.stderr)
            return 3

        audit.record("allow", cmd, meta={"dangerous": decision.danger, "source": source})
        return 0

    if command == "audit-shell":
        import audit

        cmd = sys.argv[2] if len(sys.argv) > 2 else ""
        try:
            code = int(sys.argv[3]) if len(sys.argv) > 3 else 0
        except ValueError:
            code = 1
        source = sys.argv[4] if len(sys.argv) > 4 else "agent"
        output = sys.stdin.read()
        audit.record(
            "shell",
            cmd,
            ok=(code == 0),
            meta={"exit": code, "output": output[:500], "source": source},
        )
        return 0

    if command == "running":
        return 0 if is_running() else 1

    if command == "ready":
        return 0 if is_ready() else 1

    if command == "generate":
        return _handle_generate(rest)

    if command == "cloud-json":
        # Same JSON envelope as the local engine, for cloud providers.
        started = time.time()
        model, prompt = rest[0], rest[1] if len(rest) > 1 else ""
        payload = _payload_from_args([prompt] + rest[2:])
        payload["model"] = model
        try:
            text = _postprocess(_generate_cloud(model, payload), payload)
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "model": model,
            "prompt": prompt,
            "generated_text": text,
            "elapsed_seconds": round(time.time() - started, 2),
            **({"command": text} if payload.get("command_only") else {}),
        }, ensure_ascii=False))
        return 0

    if command == "extract":
        print(extract_bash_command(sys.stdin.read()))
        return 0

    if command == "summarize":
        print(summarize_output(sys.stdin.read()))
        return 0

    if command == "save":
        name = rest[0] if rest else "default"
        save_session(name, sys.stdin.read())
        return 0

    if command == "load":
        name = rest[0] if rest else "default"
        data = load_session(name)
        print(data["history"] if data else "")
        return 0

    if command == "skills":
        return _handle_skills(rest)

    if command == "help":
        from linux_expert import get_tool_help, needs_help

        tool = needs_help(rest[0] if rest else "")
        print(get_tool_help(tool) if tool else "")
        return 0

    if command == "compose":
        parts = json.loads(rest[0])
        print(
            compose_prompt(
                parts.get("prompt", ""),
                system=parts.get("system", ""),
                history=parts.get("history", ""),
                command_only=bool(parts.get("command_only", False)),
            )
        )
        return 0

    if command == "wifi":
        return cmd_wifi(rest)
    if command == "tools":
        return cmd_tools(rest)

    if command == "tool":
        return cmd_tool(rest)

    if command == "free":
        return cmd_free(rest)

    if command == "config":
        return cmd_config(rest)

    if command == "explain":
        return cmd_explain(rest)

    if command == "memory":
        return cmd_memory(rest)

    if command == "route":
        import router

        result = router.route(rest[0] if rest else "", system=os.environ.get("AI_SYSTEM", ""))
        if result.get("answer"):
            print(result["answer"])
            print(f"[served by: {result['provider']}] tried={result['tried']}", file=sys.stderr)
            return 0
        print("All providers failed:", result.get("errors", {}), file=sys.stderr)
        return 1

    if command == "usage":
        import router

        print(json.dumps(router.usage_stats(), indent=2, ensure_ascii=False))
        return 0

    if command == "plugins":
        return cmd_plugins(rest)

    if command == "pentest":
        return cmd_pentest(rest)

    if command == "perms":
        return cmd_perms(rest)

    if command in (
        "protect", "backup", "recover", "verify", "salvage", "backups",
        "verify-all", "recover-all", "protect-smart", "backups-prune",
        "backups-gc", "backups-diff", "recover-report",
    ):
        return cmd_recover(command, rest)

    if command in (
        "reconstruct", "protect-hard", "checkpoint", "checkpoint-load",
        "checkpoint-clear", "encrypt", "decrypt", "recover-test",
    ):
        return cmd_recover_advanced(command, rest)

    if command == "recover-audit-verify":
        import recover as rec

        result = rec.recover_audit_verify(rest[0] if rest else None)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result.get("ok") else 1

    print(f"Unknown command: {command}", file=sys.stderr)
    return 2


# ---------------------------------------------------------------------------
# Entry points for Python launcher (ai_launcher.py)
# ---------------------------------------------------------------------------

def code_agent_entry(task: str, opts: dict[str, Any], resume: str, lib_dir: str) -> int:
    """Entry point for `ai code` / `ai run`."""
    import code_agent
    generate = code_agent.build_generator(
        str(Path(lib_dir) / "ai_helper.py"), sys.executable
    )
    return code_agent.run_code_agent(
        generate,
        task=task,
        model=cast(str, opts.get("model")),
        provider=cast(str, opts.get("provider")),
        yes=opts.get("yes", False),
        max_iter=opts.get("agent_max_iter", 12),
        resume=resume,
        short=opts.get("short", False),
        fmt="json" if opts.get("json") else ("ndjson" if opts.get("ndjson") else ""),
    )


def chat_entry(opts: dict[str, Any]) -> int:
    """Entry point for `ai chat`."""
    from ai_client import is_ready, is_running

    def start_server_if_needed() -> bool:
        if is_ready():
            return True
        if is_running():
            print("Waiting for the model server to finish loading ...", file=sys.stderr)
        else:
            print("Starting the local model server (the first load can take a while) ...", file=sys.stderr)
            import subprocess
            subprocess.Popen([
                sys.executable, str(Path(__file__).parent / "ai_server.py"),
                "--model", opts.get("model", "Qwen/Qwen2.5-1.5B-Instruct"),
                "--port", os.environ.get("AI_SERVER_PORT", "8787")
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(150):
            time.sleep(2)
            if is_ready():
                return True
        print("Warning: model server did not become ready; using one-shot mode.", file=sys.stderr)
        return False

    start_server_if_needed()
    return _run_chat("", opts)


def _run_chat(history: str, opts: dict[str, Any]) -> int:
    name = opts.get("session", "default")
    print(f"ai chat — Ctrl+C or Ctrl+D to exit. Session: {name}")
    max_tokens = opts.get("max_tokens", 300)
    system = opts.get("system", "")
    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user_input:
            continue
        if user_input in ("/exit", "/quit"):
            break
        print("AI: ", end="", flush=True)
        from ai_config import load_config
        config = load_config()
        model = opts.get("model") or config.get("model", "Qwen/Qwen2.5-1.5B-Instruct")
        provider = opts.get("provider") or config.get("provider", "local")
        if provider in ("opencode", "blockrun") or model.startswith(("opencode/", "blockrun/")):
            from opencode_provider import generate as oc_generate
            response = oc_generate(user_input, model=model, system=system, history=history)
        elif provider == "distributed" or model.startswith("distributed/"):
            from distributed_provider import generate as dist_generate
            response = dist_generate(user_input, model=model, system=system, history=history)
        else:
            from ai_engine import batch_generate_with_timeout
            response = batch_generate_with_timeout(model, user_input, max_tokens, 0.7, 0.95, 120)
        print(response)
        history += f"User: {user_input}\nAssistant: {response}\n"
        from session import save_session
        save_session(name, history)
    print(f"Session saved as '{name}' (resume with: ai --resume {name}).")
    return 0


def agent_entry(task: str, opts: dict[str, Any], lib_dir: str) -> int:
    """Entry point for `ai agent`."""
    if not task:
        print('usage: ai agent "task description"', file=sys.stderr)
        return 2
    # Reuse the bash launcher's agent logic via helper
    sys.path.insert(0, lib_dir)
    from ai_engine import batch_generate_with_timeout

    model = opts.get("model", "Qwen/Qwen2.5-1.5B-Instruct")
    provider = opts.get("provider", "local")

    def generate(prompt: str, system: str = "") -> str:
        if provider in ("opencode", "blockrun") or model.startswith(("opencode/", "blockrun/")):
            from opencode_provider import generate as oc_generate
            return oc_generate(prompt, model=model, system=system)
        return batch_generate_with_timeout(model, prompt, 400, 0.7, 0.95, 120)

    # Simplified: just run one step for now
    print(f"Agent started: {task}")
    # This is a placeholder - full agent loop would go here
    return 0


def linux_entry(task: str, opts: dict[str, Any], lib_dir: str) -> int:
    """Entry point for `ai linux`."""
    if not task:
        print('usage: ai linux "task"', file=sys.stderr)
        return 2
    # Placeholder
    print(f"Linux expert agent: {task}")
    return 0


def auto_entry(task: str, opts: dict[str, Any], lib_dir: str) -> int:
    """Entry point for `ai auto` / `ai do`."""
    if not task:
        print('usage: ai auto "task" [steps] [--dry-run] [--yes] [--no-verify] [--max-time N] [--free|--local]', file=sys.stderr)
        return 2
    sys.path.insert(0, lib_dir)
    import autopilot

    from ai_engine import batch_generate_with_timeout

    model = opts.get("model", "Qwen/Qwen2.5-1.5B-Instruct")
    provider = opts.get("provider", "local")
    dry_run = opts.get("dry_run", False)
    assume_yes = opts.get("yes", False)
    verify = True
    max_time = 0
    timeout = 120
    use_free = opts.get("auto_free", False)

    def generate(prompt: str, system: str = "") -> str:
        if use_free:
            from free_ai import generate_for_agent
            return generate_for_agent(prompt, system=system)
        if provider == "opencode" or model.startswith("opencode/"):
            from opencode_provider import generate as oc_generate
            return oc_generate(prompt, model=model, system=system)
        return batch_generate_with_timeout(model, prompt, 80, 0.8, 0.95, timeout)

    def on_step(step: Any) -> None:
        status = "OK" if step.ok else "FAIL"
        print(f"[{step.number}] {status} $ {step.command or step.error}", flush=True)
        if step.output:
            print("  " + step.output[:200].replace("\n", "\n  "), flush=True)

    result = autopilot.run_autopilot(
        task, generate, max_steps=12, on_step=on_step,
        checkpoint_file=os.environ.get("AI_CHECKPOINT_FILE"),
        provider=provider, model=model, dry_run=dry_run,
        assume_yes=assume_yes, verify=verify, max_time=max_time, timeout=timeout,
    )
    print("\n" + result.summary)
    return 0 if result.done else 1


if __name__ == "__main__":
    raise SystemExit(main())
