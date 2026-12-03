"""Interactive setup wizard for ai-cli (inspired by `alphacode --wizard`)."""

import json
import shutil
from pathlib import Path

from ai_config import load_config, save_config

# Small, honest recommendation table: model id -> (file size, rough idea).
LOCAL_MODELS = [
    ("Qwen/Qwen2.5-0.5B-Instruct", "~1 GB RAM. Fast, but weak and drifts in Persian. Good for short commands."),
    ("Qwen/Qwen2.5-1.5B-Instruct", "~3 GB RAM. Balanced default: usable chat and solid bash commands."),
    ("Qwen/Qwen2.5-3B-Instruct", "~6 GB RAM. Noticeably better reasoning, several times slower on CPU."),
]

FREE_MODELS = [
    ("opencode/hy4-flash-free", "Free via the opencode CLI"),
    ("opencode/big-pickle", "Free via the opencode CLI"),
    ("blockrun/nvidia/nemotron-3.5-lightning", "Free via BlockRun (no key, remote)"),
    ("freellmapi/gpt-4o-mini", "Free via freellmapi (no key, remote)"),
]

LANGUAGES = [
    ("", "auto — answer in the language of the question"),
    ("Persian", "فارسی"),
    ("English", "English"),
    ("Arabic", "العربية"),
    ("Turkish", "Türkçe"),
]


def prompt(text: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{text}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        return default
    return value or default


def choose_provider(current: str) -> str:
    print("\nWhich provider?")
    print("  1) local    — Hugging Face model on this machine (offline, private)")
    print("  2) opencode — free cloud models (needs the opencode CLI)")
    print("  3) blockrun — free cloud models (no key, prompts are sent remotely)")
    print("  4) freellmapi — free cloud models (no key, prompts are sent remotely)")
    default = {"opencode": "2", "blockrun": "3", "freellmapi": "4"}.get(current, "1")
    choice = prompt("Select (1/2/3/4)", default)
    return {
        "2": "opencode",
        "3": "blockrun",
        "4": "freellmapi",
    }.get(choice, "local")


def choose_model(provider: str, current: str) -> str:
    if provider == "local":
        print("\nLocal models (honest trade-offs):")
        for i, (model, note) in enumerate(LOCAL_MODELS, 1):
            print(f"  {i}) {model}\n     {note}")
        choice = prompt("Select number (Enter keeps current)", "")
        if choice.isdigit() and 1 <= int(choice) <= len(LOCAL_MODELS):
            return LOCAL_MODELS[int(choice) - 1][0]
        return prompt("Hugging Face model id", current)

    print("\nFree cloud models:")
    for i, (model, note) in enumerate(FREE_MODELS, 1):
        print(f"  {i}) {model}  — {note}")
    choice = prompt("Select number (Enter for 1)", "1")
    if choice.isdigit() and 1 <= int(choice) <= len(FREE_MODELS):
        return FREE_MODELS[int(choice) - 1][0]
    return FREE_MODELS[0][0]


def choose_language(current: str) -> str:
    print("\nPreferred reply language:")
    for i, (code, label) in enumerate(LANGUAGES, 1):
        print(f"  {i}) {label}")
    default = "1"
    for i, (code, _) in enumerate(LANGUAGES, 1):
        if code == current:
            default = str(i)
    choice = prompt("Select number", default)
    if choice.isdigit() and 1 <= int(choice) <= len(LANGUAGES):
        return LANGUAGES[int(choice) - 1][0]
    return current


def _positive_number(value: str, default, cast):
    try:
        parsed = cast(value)
        return parsed if parsed > 0 else default
    except (TypeError, ValueError):
        return default


def run_wizard(path: Path | None = None) -> str:
    """Run the interactive wizard and save config. Returns the config path."""
    cfg = load_config(path)
    print("ai-cli setup wizard")
    print("=" * 44)

    provider = choose_provider(cfg["provider"])
    model = choose_model(provider, cfg["model"])
    language = choose_language(str(cfg.get("language", "")))

    temperature = _positive_number(
        prompt("Temperature (0 = deterministic, 0.7 is default)", str(cfg["temperature"])), cfg["temperature"], float
    )
    if temperature > 1.5:
        temperature = 1.5
    max_tokens = _positive_number(
        prompt("Max new tokens per answer", str(cfg["max_tokens"])), cfg["max_tokens"], int
    )

    cfg.update({
        "provider": provider,
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "language": language,
    })
    saved = save_config(cfg, path)

    print()
    print("Saved configuration:")
    print(json.dumps(cfg, indent=2, ensure_ascii=False))
    print(f"\nConfig file: {saved}")

    if provider == "opencode" and not shutil.which("opencode") and not shutil.which("opencode2"):
        print("Note: the opencode CLI is not installed — cloud models will be unavailable.")
        print("      Install it, or switch back with: ai config set provider local")
    if provider == "blockrun":
        print("Note: BlockRun is remote — do not send secrets or private files.")
    if provider == "freellmapi":
        print("Note: freellmapi is remote — do not send secrets or private files.")
    print("\nTry: ai \"hello\"   |   ai --help")
    return saved
