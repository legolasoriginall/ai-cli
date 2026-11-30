"""Unified CLI helper for ai-cli.

Bundles all small Python-side operations into a single interpreter call so
the bash launcher does not spawn 3-5 separate Python processes per turn.
Used internally by the `ai` shell script.

Usage:
    ai_helper.py <command> [args...]

Commands:
    running              -> exit 0 if server is up, 1 otherwise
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

from ai_client import generate, is_running
from ai_utils import compose_prompt
from linux_expert import summarize_output
from session import load_session, save_session


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: ai_helper.py <command> [args]", file=sys.stderr)
        return 2

    command = sys.argv[1]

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

    def _handle_ai_error(exc):
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # Route OpenCode free models through the opencode CLI (no torch needed).
    if command == "generate":
        if len(sys.argv) > 2 and sys.argv[2].strip().startswith("{"):
            payload = json.loads(sys.argv[2])
        else:
            args = sys.argv[2:] + [""] * (7 - len(sys.argv[2:]))
            payload = {
                "prompt": args[0],
                "max_new_tokens": int(args[1] or 150),
                "history": args[2],
                "system": args[3],
                "command_only": args[4] == "1",
                "temperature": float(args[5] or 0.8),
                "top_p": float(args[6] or 0.95),
                "model": args[7] if len(args) > 7 else "",
                "session": args[8] if len(args) > 8 else "",
                "failover": (args[9] != "0") if len(args) > 9 else True,
            }
        model = payload.get("model", "")
        if model.startswith("blockrun/") or payload.get("provider") == "blockrun":
            from blockrun_provider import DEFAULT_MODEL as BR_DEFAULT
            from blockrun_provider import generate as br_generate
            name = model.split("/", 1)[1] if model.startswith("blockrun/") else (model or BR_DEFAULT)
            try:
                text = br_generate(
                    payload.get("prompt", ""),
                    model=name or BR_DEFAULT,
                    system=payload.get("system", ""),
                    history=payload.get("history", ""),
                )
            except Exception as exc:  # noqa: BLE001
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            if payload.get("command_only"):
                from ai_utils import extract_bash_command
                text = extract_bash_command(text)
            print(text)
            return 0
        if model.startswith("opencode/"):
            from opencode_provider import generate as oc_generate
            try:
                text = oc_generate(
                    payload.get("prompt", ""),
                    model=model,
                    system=payload.get("system", ""),
                    history=payload.get("history", ""),
                    session=payload.get("session", ""),
                )
            except Exception as exc:  # noqa: BLE001
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            if payload.get("command_only"):
                from ai_utils import extract_bash_command
                text = extract_bash_command(text)
            print(text)
            return 0
        # Local provider: try it, with optional automatic cloud failover.
        try:
            print(generate(payload))
            return 0
        except Exception as exc:
            if not payload.get("failover", True):
                raise
            from opencode_provider import DEFAULT_MODEL as OC_DEFAULT
            from opencode_provider import generate as oc_generate
            print(f"[failover] local failed ({str(exc)[:100]}); using free OpenCode model", file=sys.stderr)
            text = oc_generate(
                payload.get("prompt", ""),
                model=OC_DEFAULT,
                system=payload.get("system", ""),
                history=payload.get("history", ""),
            )
            if payload.get("command_only"):
                from ai_utils import extract_bash_command
                text = extract_bash_command(text)
            print(text)
            return 0

    if command == "extract":
        print(extract_bash_command(sys.stdin.read()))
        return 0

    if command == "summarize":
        print(summarize_output(sys.stdin.read()))
        return 0

    if command == "save":
        name = sys.argv[2] if len(sys.argv) > 2 else "default"
        save_session(name, sys.stdin.read())
        return 0

    if command == "load":
        name = sys.argv[2] if len(sys.argv) > 2 else "default"
        data = load_session(name)
        print(data["history"] if data else "")
        return 0

    if command == "help":
        from linux_expert import get_tool_help, needs_help
        tool = needs_help(sys.argv[2] if len(sys.argv) > 2 else "")
        print(get_tool_help(tool) if tool else "")
        return 0

    if command == "compose":
        parts = json.loads(sys.argv[2])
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
        import ai_config
        action = sys.argv[2] if len(sys.argv) > 2 else "show"
        key = sys.argv[3] if len(sys.argv) > 3 else ""
        value = sys.argv[4] if len(sys.argv) > 4 else None
        cfg = ai_config.load_config()
        if action in ("show", "list"):
            print(json.dumps(cfg, indent=2, ensure_ascii=False))
        elif action == "get":
            print(cfg.get(key, ""))
        elif action == "set":
            if value is None:
                print("Usage: ai config set <key> <value>", file=sys.stderr)
                return 1
            # Coerce numbers/booleans.
            if value.lower() in ("true", "false"):
                cfg[key] = value.lower() == "true"
            else:
                try:
                    cfg[key] = int(value)
                except ValueError:
                    try:
                        cfg[key] = float(value)
                    except ValueError:
                        cfg[key] = value
            print("Saved:", ai_config.save_config(cfg))
        elif action == "path":
            print(ai_config.DEFAULT_PATH)
        elif action == "reset":
            print("Reset:", ai_config.init_config())
        elif action == "init":
            print("Created:", ai_config.init_config())
        else:
            print("Usage: ai config [show|get|set|path|reset|init]", file=sys.stderr)
            return 1
        return 0

    if command == "config" + "_unused":
        return 0

    if command == "explain":
        # ai explain "command" -> concise explanation using KB + model
        from linux_kb import retrieve_relevant
        topic = sys.argv[2] if len(sys.argv) > 2 else ""
        if not topic:
            print("Usage: ai explain <command>", file=sys.stderr)
            return 1
        matches = retrieve_relevant(topic, top_n=3)
        kb_text = "\n".join(
            f"- {m[0]} ({m[1]}): {m[2]}; flags: {m[3]}; e.g. {m[4]}" for m in matches
        ) or "no KB match"
        prompt = (
            f"Explain the Linux command '{topic}' concisely: what it does, key flags, "
            f"one example. Use this reference if relevant:\n{kb_text}"
        )
        try:
            if os.environ.get("AI_PROVIDER", "local") == "opencode":
                from opencode_provider import generate as oc_generate
                print(oc_generate(prompt))
            else:
                from ai_engine import batch_generate
                print(batch_generate("Qwen/Qwen2.5-0.5B-Instruct", prompt, 120, 0.7, 0.95))
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if command == "memory":
        import memory as mem
        action = sys.argv[2] if len(sys.argv) > 2 else "list"
        text = sys.argv[3] if len(sys.argv) > 3 else ""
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

    if command == "route":
        import router
        result = router.route(sys.argv[2] if len(sys.argv) > 2 else "", system=os.environ.get("AI_SYSTEM", ""))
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
        import plugins as plug
        action = sys.argv[2] if len(sys.argv) > 2 else "list"
        name = sys.argv[3] if len(sys.argv) > 3 else ""
        pargs = sys.argv[4:] if len(sys.argv) > 4 else []
        if action in ("list", "ls"):
            items = plug.list_plugins()
            if not items:
                print("No plugins. Add executables to ~/.ai-cli/tools/")
            for item in items:
                print(f"  {item['name']} {item['args']}: {item['desc']}")
        elif action == "run":
            out, code = plug.run_plugin(name, pargs)
            print(out)
            return code
        else:
            print("Usage: ai plugins [list|run] [name] [args...]", file=sys.stderr)
            return 1
        return 0

    if command == "perms":
        import json
        import permissions as perms
        action = sys.argv[2] if len(sys.argv) > 2 else "list"
        path = sys.argv[3] if len(sys.argv) > 3 else ""
        kind = sys.argv[4] if len(sys.argv) > 4 else "read"
        if action in ("list", "ls"):
            print(json.dumps(perms.list_permissions(), indent=2))
        elif action == "grant":
            perms.grant(path, kind); print(json.dumps(perms.list_permissions(), indent=2))
        elif action == "revoke":
            perms.revoke(path); print(json.dumps(perms.list_permissions(), indent=2))
        elif action == "system":
            perms.grant_system(); print(json.dumps(perms.list_permissions(), indent=2))
        elif action == "check":
            print("granted" if perms.is_granted(path, kind) else "not granted")
            print("os_access:" + str(perms.os_access(path)))
        else:
            print("Usage: ai perms [list|grant|revoke|system|check] [path] [kind]", file=sys.stderr); return 1
        return 0

    if command in ("protect", "backup", "recover", "verify", "salvage", "backups", "verify-all", "recover-all", "protect-smart", "backups-prune", "backups-gc", "backups-diff", "recover-report"):
        import json as _json
        import recover as rec
        try:
            if command == "protect":
                keep = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None
                print(_json.dumps(rec.protect(sys.argv[2], keep=keep), indent=2, ensure_ascii=False))
            elif command == "backup":
                keep = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None
                print(_json.dumps(rec.protect(sys.argv[2], keep=keep), indent=2, ensure_ascii=False))
            elif command == "recover":
                version = int(sys.argv[3]) if len(sys.argv) > 3 else None
                print(_json.dumps(rec.recover(sys.argv[2], version), indent=2, ensure_ascii=False))
            elif command == "verify":
                print(_json.dumps(rec.verify(sys.argv[2]), indent=2, ensure_ascii=False))
            elif command == "salvage":
                print(_json.dumps(rec.salvage(sys.argv[2], sys.argv[3]), indent=2, ensure_ascii=False))
            elif command == "backups":
                print(_json.dumps(rec.list_backups(sys.argv[2]), indent=2, ensure_ascii=False))
            elif command == "verify-all":
                print(_json.dumps(rec.verify_all(sys.argv[2]), indent=2, ensure_ascii=False))
            elif command == "protect-smart":
                print(_json.dumps(rec.protect_smart(sys.argv[2]), indent=2, ensure_ascii=False))
            elif command == "recover-all":
                print(_json.dumps(rec.recover_all(sys.argv[2]), indent=2, ensure_ascii=False))
            elif command == "backups-prune":
                keep = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else 10
                print(_json.dumps(rec.backups_prune(sys.argv[2], keep=keep), indent=2, ensure_ascii=False))
            elif command == "backups-gc":
                keep = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else 10
                root = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
                print(_json.dumps(rec.backups_gc(root, keep=keep), indent=2, ensure_ascii=False))
            elif command == "backups-diff":
                left = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None
                right = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] else "current"
                print(_json.dumps(rec.backups_diff(sys.argv[2], left=left, right=right), indent=2, ensure_ascii=False))
            elif command == "recover-report":
                path = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
                limit = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None
                print(_json.dumps(rec.recover_report(path, limit=limit), indent=2, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr); return 1
        return 0

    if command in ("reconstruct", "watch", "protect-hard", "checkpoint", "checkpoint-load", "checkpoint-clear", "encrypt", "decrypt", "recover-test"):
        import json as _json
        import recover_advanced as ra
        try:
            if command == "reconstruct":
                ai_inpaint = len(sys.argv) > 4 and sys.argv[4] == "ai"
                print(_json.dumps(ra.reconstruct(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None, ai_inpaint=ai_inpaint), indent=2, ensure_ascii=False))
            elif command == "protect-hard":
                keep = int(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None
                print(_json.dumps(ra.protect_hardlinked(sys.argv[2], keep=keep), indent=2, ensure_ascii=False))
            elif command == "checkpoint":
                checkpoint_file = sys.argv[3] if len(sys.argv) > 3 else None
                ra.checkpoint(_json.loads(sys.argv[2] if len(sys.argv) > 2 else "{}"), checkpoint_file=checkpoint_file)
                print("checkpoint saved")
            elif command == "checkpoint-load":
                checkpoint_file = sys.argv[2] if len(sys.argv) > 2 else None
                print(_json.dumps(ra.load_checkpoint(checkpoint_file=checkpoint_file) or {}, indent=2, ensure_ascii=False))
            elif command == "checkpoint-clear":
                checkpoint_file = sys.argv[2] if len(sys.argv) > 2 else None
                ra.clear_checkpoint(checkpoint_file=checkpoint_file); print("checkpoint cleared")
            elif command == "encrypt":
                print(_json.dumps(ra.encrypt_backup(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None), indent=2))
            elif command == "decrypt":
                print(_json.dumps(ra.decrypt_backup(sys.argv[2], sys.argv[3], sys.argv[4]), indent=2))
            elif command == "recover-test":
                args = sys.argv[2:]
                full = "--full" in args
                args = [a for a in args if a != "--full"]
                target = args[0] if args else "."
                if full:
                    import recover_full_test
                    result = recover_full_test.recover_full_test(target)
                    print(_json.dumps(result, indent=2, ensure_ascii=False))
                    return 0 if result.get("ok") else 1
                result = ra.recover_self_test(target)
                print(_json.dumps(result, indent=2))
                return 0 if result.get("ok", True) else 1
        except Exception as exc:  # noqa: BLE001
            print(f"Error: {exc}", file=sys.stderr); return 1
        return 0

    if command == "recover-audit-verify":
        import json as _json
        import recover as rec
        path = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
        print(_json.dumps(rec.recover_audit_verify(path), indent=2, ensure_ascii=False))
        return 0 if rec.recover_audit_verify(path)["ok"] else 1

    print(f"Unknown command: {command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
