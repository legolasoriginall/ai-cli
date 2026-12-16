#!/usr/bin/env python3
"""ai-cli launcher core — environment resolution, config loading, argument parsing.

This module replaces the complex bash logic in the `ai` launcher with clean Python.
The bash wrapper becomes a thin shim that calls `ai_launcher.main()`.
"""

import logging
import os
import sys
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger(__name__)

VERSION = "6.2.0"

# Default model
DEFAULT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"

# System prompts
LINUX_SYSTEM_PROMPT = (
    "You are an expert Linux sysadmin. Reply with ONE bash command inside a "
    "`bash` fenced block, or TASK_COMPLETE when the task is finished. "
    "Prefer POSIX tools. Use the previous [Output] to decide the next step. "
    "Never print explanations outside the code block. If a listed skill matches "
    "the task, first reply with exactly: LOAD_SKILL <name>"
)

# Linux max tokens
LINUX_MAX_TOKENS = int(os.environ.get("AI_LINUX_MAX_TOKENS", "300"))


def resolve_paths() -> tuple[str, str, str]:
    """
    Resolve AI_SELF_DIR, LIB_DIR, ENGINE, HELPER, SERVER paths.
    Returns (AI_SELF_DIR, LIB_DIR, ENGINE).
    """
    # AI_SELF_DIR: directory containing the launcher (bash script or this module)
    if getattr(sys, "frozen", False):
        # Running as compiled binary (e.g., PyInstaller)
        ai_self_dir = Path(sys.executable).parent
    else:
        # Running from source
        ai_self_dir = Path(__file__).resolve().parent

    # Source candidate: env.sh locations
    env_candidates: list[str | Path] = [
        os.environ.get("AI_ENV_FILE", ""),
        ai_self_dir / "env.sh",
        ai_self_dir.parent / "lib" / "ai" / "env.sh",
        Path("/usr/local/lib/ai/env.sh"),
        Path.home() / ".local" / "lib" / "ai" / "env.sh",
    ]

    # Source env.sh if found
    for candidate in env_candidates:
        if candidate and Path(candidate).exists():
            # Note: we can't actually source bash env.sh from Python easily.
            # The bash launcher still sources env.sh before calling Python.
            # This function is for when Python is the entry point.
            pass

    # Determine ENGINE (ai_engine.py)
    engine = os.environ.get("AI_ENGINE", "")
    if not engine or not Path(engine).exists():
        for candidate in [
            ai_self_dir / "ai_engine.py",
            ai_self_dir.parent / "lib" / "ai" / "ai_engine.py",
            Path("/usr/local/lib/ai/ai_engine.py"),
            Path.home() / ".local" / "lib" / "ai" / "ai_engine.py",
        ]:
            if candidate.exists():
                engine = str(candidate)
                break

    if not engine or not Path(engine).exists():
        sys.exit("Error: ai_engine.py not found. Run install.sh first.")

    lib_dir = str(Path(engine).parent)
    os.environ["AI_ENGINE"] = engine

    return str(ai_self_dir), lib_dir, engine


def load_config(lib_dir: str) -> dict[str, Any]:
    """Load configuration from file + env vars."""
    sys.path.insert(0, lib_dir)
    try:
        from ai_config import load_config as _load_config
        result: dict[str, Any] = _load_config()
        return result
    except Exception as load_error:  # noqa: BLE001
        LOGGER.warning("Failed to load config: %s", load_error)
        return {}


def get_config_value(config: dict[str, Any], key: str, default: str = "") -> str:
    """Get config value with proper type handling."""
    if key not in config:
        return default
    val = config[key]
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def build_defaults(config: dict[str, Any]) -> dict[str, Any]:
    """Build the default values dict from config + env."""
    defaults = {
        "model": config.get("model", DEFAULT_MODEL),
        "provider": config.get("provider", "local"),
        "temperature": float(config.get("temperature", 0.7)),
        "top_p": float(config.get("top_p", 0.95)),
        "max_tokens": int(config.get("max_tokens", 300)),
        "agent_max_iter": int(config.get("agent_max_iter", 10)),
        "system": config.get("system", ""),
        "failover": bool(config.get("failover", True)),
        "language": config.get("language", ""),
        "distributed_url": config.get("distributed_url", "http://127.0.0.1:8080"),
    }
    # Environment variables override config file
    env_map = {
        "AI_MODEL": "model",
        "AI_PROVIDER": "provider",
        "AI_TEMPERATURE": "temperature",
        "AI_TOP_P": "top_p",
        "AI_MAX_TOKENS": "max_tokens",
        "AI_AGENT_MAX_ITER": "agent_max_iter",
        "AI_SYSTEM": "system",
        "AI_LANGUAGE": "language",
        "AI_DISTRIBUTED_URL": "distributed_url",
    }
    for env_key, cfg_key in env_map.items():
        if env_key in os.environ:
            val = os.environ[env_key]
            if cfg_key in ("temperature", "top_p"):
                defaults[cfg_key] = float(val)
            elif cfg_key in ("max_tokens", "agent_max_iter"):
                defaults[cfg_key] = int(val)
            elif cfg_key == "failover":
                defaults[cfg_key] = val.lower() in ("1", "true", "yes", "on")
            else:
                defaults[cfg_key] = val
    return defaults


def parse_args(argv: list[str]) -> dict[str, Any]:
    """
    Parse command line arguments.
    Returns dict with: mode, prompt, options, subcommands.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="ai",
        description="Free AI CLI for Linux",
        add_help=False,
    )

    # Global options
    parser.add_argument("-m", "--model", help="Hugging Face model id")
    parser.add_argument("--provider", choices=["local", "opencode", "blockrun", "distributed"])
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--top-p", type=float)
    parser.add_argument("--stream", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--ndjson", action="store_true")
    parser.add_argument("--short", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--command-only", action="store_true")
    parser.add_argument("--output", help="Output file")
    parser.add_argument("-f", "--file", help="Attach file to prompt")
    parser.add_argument("-p", "--prompt", help="Explicit prompt")
    parser.add_argument("-s", "--system", help="System instruction")
    parser.add_argument("--session", help="Cloud session id")
    parser.add_argument("--no-failover", action="store_true")
    parser.add_argument("--yes", "-y", action="store_true")
    parser.add_argument("--sandbox", action="store_true",
                        help="Run model commands in the OS sandbox (bwrap/systemd/rlimit)")
    parser.add_argument("--no-sandbox", action="store_true",
                        help="Disable the sandbox even if AI_SANDBOX is set")
    parser.add_argument("--free", action="store_true")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--agent-max-iter", type=int)
    parser.add_argument("--port", type=int)
    parser.add_argument("--help", "-h", action="store_true")
    parser.add_argument("--version", "-v", action="store_true")
    parser.add_argument("--resume", nargs="?", const="default")

    # Subcommands (mutually exclusive with positional prompt)
    subparsers = parser.add_subparsers(dest="subcommand")

    subparsers.add_parser("chat", help="Interactive chat")
    subparsers.add_parser("code", help="Coding agent (REPL)")
    subparsers.add_parser("repl", help="Alias of code")
    subparsers.add_parser("agent", help="ReAct agent")
    subparsers.add_parser("linux", help="Linux expert agent")
    subparsers.add_parser("auto", help="Autonomous autopilot")
    subparsers.add_parser("do", help="Alias of auto")
    subparsers.add_parser("swarm", help="Parallel sub-agents")
    subparsers.add_parser("serve", help="Start model server")
    subparsers.add_parser("stop", help="Stop model server")
    subparsers.add_parser("cache", help="Cache stats/clear")
    subparsers.add_parser("bench", help="Benchmark tok/s")
    subparsers.add_parser("shell", help="Shell integration")
    subparsers.add_parser("kb", help="Knowledge base")
    subparsers.add_parser("skills", help="Manage skills")
    subparsers.add_parser("free", help="Free provider discovery")
    subparsers.add_parser("tools", help="Search Linux tools")
    subparsers.add_parser("tool", help="Tool guidance")
    subparsers.add_parser("models", help="List free models")
    subparsers.add_parser("test", help="Run tests")
    subparsers.add_parser("init", help="Setup wizard")
    subparsers.add_parser("doctor", help="Health check")
    subparsers.add_parser("usage", help="Provider stats")
    subparsers.add_parser("explain", help="Explain a command")
    subparsers.add_parser("config", help="Config management")
    subparsers.add_parser("session", help="Session management")
    subparsers.add_parser("prompt", help="Prompt templates")
    subparsers.add_parser("memory", help="Long-term memory")
    subparsers.add_parser("plugins", help="Custom plugins")
    subparsers.add_parser("pentest", help="Security scanning")
    subparsers.add_parser("mcp", help="MCP servers")
    subparsers.add_parser("perms", help="Path permissions")
    subparsers.add_parser("grant", help="Grant path access")
    subparsers.add_parser("revoke", help="Revoke path access")
    subparsers.add_parser("protect", help="Backup file")
    subparsers.add_parser("backup", help="Alias of protect")
    subparsers.add_parser("recover", help="Restore backup")
    subparsers.add_parser("verify", help="Verify backup")
    subparsers.add_parser("schedule", help="Scheduled tasks")
    subparsers.add_parser("wifi", help="WiFi assessment")

    # Positional prompt (for non-subcommand modes)
    parser.add_argument("prompt", nargs=argparse.REMAINDER)

    args = parser.parse_args(argv)

    # Handle help/version early
    if args.help:
        parser.print_help()
        sys.exit(0)
    if args.version:
        LOGGER.info("ai %s", VERSION)
        sys.exit(0)

    # Determine mode
    mode = "generate"
    if args.subcommand:
        mode = args.subcommand
    elif not args.prompt and not args.resume and sys.stdin.isatty():
        # Bare `ai` in TTY -> coding agent
        mode = "code"

    # Build prompt from positional args. `-p` stores a single string,
    # the positional REMAINDER stores a list — handle both.
    if args.prompt:
        prompt = args.prompt if isinstance(args.prompt, str) else " ".join(args.prompt)
    else:
        prompt = ""

    return {
        "mode": mode,
        "prompt": prompt,
        "resume_name": args.resume if args.resume is not None else None,
        "options": {
            "model": args.model,
            "provider": args.provider,
            "max_tokens": args.max_tokens,
            "temperature": args.temperature,
            "top_p": args.top_p,
            "stream": args.stream,
            "execute": args.execute,
            "json": args.json,
            "ndjson": args.ndjson,
            "short": args.short,
            "dry_run": args.dry_run,
            "command_only": args.command_only,
            "output": args.output,
            "input_file": args.file,
            "system": args.system,
            "session": args.session,
            "no_failover": args.no_failover,
            "yes": args.yes,
            "sandbox": args.sandbox,
            "no_sandbox": args.no_sandbox,
            "free": args.free,
            "local": args.local,
            "agent_max_iter": args.agent_max_iter,
            "port": args.port,
        },
        "subcommand_args": args.prompt if args.prompt else [],
    }


def main(argv: list[str] | None = None) -> int:
    """Main entry point for Python-based launcher."""
    if argv is None:
        argv = sys.argv[1:]

    # Resolve paths
    _ai_self_dir, lib_dir, engine = resolve_paths()

    # Load config
    config = load_config(lib_dir)
    defaults = build_defaults(config)

    # Parse args
    parsed = parse_args(argv)

    # Merge defaults with parsed options
    opts = parsed["options"]
    for key, val in defaults.items():
        if opts.get(key) is None:
            opts[key] = val

    # Handle --free/--local for autopilot
    if opts.get("free"):
        opts["auto_free"] = True
    if opts.get("local"):
        opts["auto_free"] = False

    # Set environment for subprocesses
    os.environ["AI_PYTHON"] = os.environ.get("AI_PYTHON", "python3")
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    os.environ["TRANSFORMERS_VERBOSITY"] = "error"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["AI_ENGINE"] = engine

    # Dispatch to appropriate handler
    mode = parsed["mode"]
    prompt = parsed["prompt"]
    resume_name = parsed["resume_name"]
    # Import helpers
    sys.path.insert(0, lib_dir)
    import ai_helper

    # Dispatch
    if mode == "code":
        return ai_helper.code_agent_entry(prompt, opts, resume_name, lib_dir)
    elif mode == "chat":
        return ai_helper.chat_entry(opts)
    elif mode == "agent":
        return ai_helper.agent_entry(prompt, opts, lib_dir)
    elif mode == "linux":
        return ai_helper.linux_entry(prompt, opts, lib_dir)
    elif mode == "auto":
        return ai_helper.auto_entry(prompt, opts, lib_dir)
    # ... other modes would dispatch to ai_helper functions
    else:
        # Fallback to bash launcher for unimplemented modes
        import subprocess
        return subprocess.call(["bash", str(Path(__file__).with_name("ai"))] + argv)


if __name__ == "__main__":
    sys.exit(main())
