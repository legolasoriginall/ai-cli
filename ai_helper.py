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

NOTE: this module deliberately avoids importing torch/transformers (~14s cold
start). All chat/agent bookkeeping therefore costs only ~0.2s per call.
"""

import json
import os
import sys
import time
from pathlib import Path

from ai_client import generate, is_ready, is_running
from ai_utils import compose_prompt, extract_bash_command
from linux_expert import summarize_output
from session import load_session, save_session

# Keys accepted in a JSON generate payload.
PAYLOAD_KEYS = (
    "prompt", "max_new_tokens", "history", "system", "command_only",
    "temperature", "top_p", "model", "session", "failover", "provider",
)


def _payload_from_args(args: list) -> dict:
    """Build a generate payload from positional arguments.

    Convention (matches the bash launcher):
        prompt max_tokens history system command_only temperature top_p model session failover
    """
    padded = list(args) + [""] * 10

    def num(value, cast, default):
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
        "failover": padded[9] not in ("0", "false", "False"),
    }


def _postprocess(text: str, payload: dict) -> str:
    if payload.get("command_only"):
        return extract_bash_command(text)
    return text


def _generate_cloud(model: str, payload: dict) -> str:
    """Generate with a cloud provider (no torch import needed)."""
    if model.startswith("blockrun/") or payload.get("provider") == "blockrun":
        from blockrun_provider import DEFAULT_MODEL as BR_DEFAULT
        from blockrun_provider import generate as br_generate

        name = model.split("/", 1)[1] if model.startswith("blockrun/") else (model or BR_DEFAULT)
        return br_generate(
            payload.get("prompt", ""),
            model=name or BR_DEFAULT,
            system=payload.get("system", ""),
            history=payload.get("history", ""),
        )

    from opencode_provider import generate as oc_generate

    return oc_generate(
        payload.get("prompt", ""),
        model=model,
        system=payload.get("system", ""),
        history=payload.get("history", ""),
        session=payload.get("session", ""),
    )


def _handle_generate(args: list) -> int:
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

    if model.startswith("blockrun/") or model.startswith("opencode/") or provider in ("blockrun", "opencode"):
        try:
            print(_postprocess(_generate_cloud(model or provider, payload), payload))
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    # Local provider: try the server/engine, optionally fail over to the cloud.
    try:
        print(_postprocess(generate(payload), payload))
        return 0
    except Exception as exc:  # noqa: BLE001
        if not payload.get("failover", True):
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        from opencode_provider import DEFAULT_MODEL as OC_DEFAULT
        from opencode_provider import is_available as oc_available

        if not oc_available():
            print(f"Error: local model failed ({str(exc)[:200]})", file=sys.stderr)
            print("Hint: no cloud fallback available (OpenCode CLI not installed).", file=sys.stderr)
            return 1
        print(f"[failover] local failed ({str(exc)[:100]}); using free OpenCode model", file=sys.stderr)
        try:
            print(_postprocess(_generate_cloud(OC_DEFAULT, payload), payload))
            return 0
        except Exception as cloud_exc:  # noqa: BLE001
            print(f"Error: {cloud_exc}", file=sys.stderr)
            return 1


def cmd_config(argv: list) -> int:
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


def cmd_explain(argv: list) -> int:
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
    try:
        print(_generate_cloud("opencode/hy4-flash-free", {"prompt": prompt}))
        return 0
    except Exception:  # noqa: BLE001 - fall back to the local model
        try:
            from ai_engine import batch_generate

            print(batch_generate("Qwen/Qwen2.5-1.5B-Instruct", prompt, 200, 0.3, 0.95))
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            return 1


def cmd_memory(argv: list) -> int:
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


def cmd_plugins(argv: list) -> int:
    import plugins as plug

    action = argv[0] if argv else "list"
    if action in ("list", "ls"):
        items = plug.list_plugins()
        if not items:
            print("No plugins. Add executables to ~/.ai-cli/tools/")
        for item in items:
            print(f"  {item['name']} {item['args']}: {item['desc']}")
        return 0
    if action == "run":
        name = argv[1] if len(argv) > 1 else ""
        out, code = plug.run_plugin(name, argv[2:])
        print(out)
        return code
    print("Usage: ai plugins [list|run] [name] [args...]", file=sys.stderr)
    return 1


def cmd_perms(argv: list) -> int:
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


def cmd_recover(command: str, argv: list) -> int:
    import recover as rec

    def arg(index):
        return argv[index] if len(argv) > index and argv[index] else None

    def as_int(index, default=None):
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
            if not arg(0) or not arg(1):
                print("Usage: ai salvage <src> <dst>", file=sys.stderr)
                return 1
            print(json.dumps(rec.salvage(arg(0), arg(1)), indent=2, ensure_ascii=False))
        elif command == "backups":
            print(json.dumps(rec.list_backups(arg(0)), indent=2, ensure_ascii=False))
        elif command == "verify-all":
            print(json.dumps(rec.verify_all(arg(0) or "."), indent=2, ensure_ascii=False))
        elif command == "protect-smart":
            print(json.dumps(rec.protect_smart(arg(0) or "."), indent=2, ensure_ascii=False))
        elif command == "recover-all":
            print(json.dumps(rec.recover_all(arg(0) or "."), indent=2, ensure_ascii=False))
        elif command == "backups-prune":
            print(json.dumps(rec.backups_prune(arg(0) or ".", keep=as_int(1, 10)), indent=2, ensure_ascii=False))
        elif command == "backups-gc":
            print(json.dumps(rec.backups_gc(arg(0), keep=as_int(1, 10)), indent=2, ensure_ascii=False))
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


def cmd_recover_advanced(command: str, argv: list) -> int:
    import recover_advanced as ra

    def arg(index):
        return argv[index] if len(argv) > index and argv[index] else None

    try:
        if command == "reconstruct":
            ai_inpaint = len(argv) > 2 and argv[2] == "ai"
            print(json.dumps(ra.reconstruct(arg(0), arg(1), ai_inpaint=ai_inpaint), indent=2, ensure_ascii=False))
        elif command == "protect-hard":
            keep = int(argv[1]) if arg(1) else None
            print(json.dumps(ra.protect_hardlinked(arg(0), keep=keep), indent=2, ensure_ascii=False))
        elif command == "checkpoint":
            ra.checkpoint(json.loads(arg(0) or "{}"), checkpoint_file=arg(1))
            print("checkpoint saved")
        elif command == "checkpoint-load":
            print(json.dumps(ra.load_checkpoint(checkpoint_file=arg(0)) or {}, indent=2, ensure_ascii=False))
        elif command == "checkpoint-clear":
            ra.clear_checkpoint(checkpoint_file=arg(0))
            print("checkpoint cleared")
        elif command == "encrypt":
            if not arg(0) or not arg(1):
                print("Usage: ai encrypt-backup <src> <password> [dst]", file=sys.stderr)
                return 1
            print(json.dumps(ra.encrypt_backup(arg(0), arg(1), arg(2)), indent=2))
        elif command == "decrypt":
            if not arg(0) or not arg(1):
                print("Usage: ai decrypt-backup <src> <password> [dst]", file=sys.stderr)
                return 1
            print(json.dumps(ra.decrypt_backup(arg(0), arg(1), arg(2)), indent=2))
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


def _handle_skills(args: list) -> int:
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
        skill = sk.get(rest[0])
        if not skill:
            print(f"No such skill: {rest[0]} (see ai skills list)", file=sys.stderr)
            return 1
        print(skill.render())
        return 0

    if sub == "match":
        query = " ".join(rest)
        hits = sk.matching(query, limit=3)
        if not hits:
            print("No matching skills.")
            return 1
        for skill in hits:
            print(f"{skill.name}: {skill.short}")
        return 0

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

    if sub == "system":
        # Print only the catalogue — used by the launcher to build prompts.
        print(sk.catalogue())
        return 0

    print(f"unknown skills subcommand: {sub}", file=sys.stderr)
    return 2


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("Usage: ai_helper.py <command> [args]", file=sys.stderr)
        return 2

    command, rest = args[0], args[1:]

    # Shared safety gate for `ai agent` and `ai linux`: the same permission
    # policy, dangerous-command confirmation and audit trail as autopilot.
    if command == "guard":
        import audit
        import permissions
        from autopilot import confirm_dangerous, dangerous_reason

        cmd = sys.argv[2] if len(sys.argv) > 2 else ""
        assume_yes = len(sys.argv) > 3 and sys.argv[3] == "1"
        source = sys.argv[4] if len(sys.argv) > 4 else "agent"
        if not cmd.strip():
            print("blocked: empty command", file=sys.stderr)
            return 3

        policy = permissions.check_command(cmd)
        violations = "; ".join(
            f"{item['path']} ({item['kind']})" for item in policy["violations"]
        )
        if violations:
            reason = f"path access not granted: {violations}"
            audit.record("blocked", cmd, ok=False, meta={"reason": reason, "source": source})
            print(f"blocked: {reason}", file=sys.stderr)
            return 3

        danger = dangerous_reason(cmd)
        if danger and not confirm_dangerous(cmd, danger, assume_yes=assume_yes):
            reason = f"dangerous command not confirmed: {danger}"
            audit.record("blocked", cmd, ok=False, meta={"reason": reason, "source": source})
            print(f"blocked: {reason}", file=sys.stderr)
            return 3

        audit.record("allow", cmd, meta={"dangerous": danger, "source": source})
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


if __name__ == "__main__":
    sys.exit(main())
