"""Interactive setup wizard for ai-cli (inspired by `alphacode --wizard`)."""

import json
import os
from pathlib import Path

from ai_config import DEFAULT_PATH, DEFAULTS, load_config, save_config
from opencode_provider import FREE_MODELS, is_available


def prompt(text: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{text}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        return default
    return value or default


def choose_provider(current: str) -> str:
    print("\nChoose a provider:")
    print("  1) local    — Hugging Face model on your CPU (offline, private)")
    print("  2) opencode — free cloud models, no API key (needs opencode CLI)")
    choice = prompt("Select (1/2)", "1" if current != "opencode" else "2")
    return "opencode" if choice == "2" else "local"


def choose_model(provider: str, current: str) -> str:
    if provider == "opencode":
        print("\nFree models:")
        for i, model in enumerate(FREE_MODELS, 1):
            print(f"  {i:2}) {model}")
        choice = prompt("Select number (Enter for default)", "1")
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(FREE_MODELS):
                return FREE_MODELS[idx]
        except ValueError:
            pass
        return FREE_MODELS[0]
    return prompt("Hugging Face model id", current)


def run_wizard(path: Path | None = None) -> str:
    """Run the interactive wizard and save config. Returns the config path."""
    cfg = load_config(path)
    print("ai-cli setup wizard")
    print("=" * 40)

    provider = choose_provider(cfg["provider"])
    model = choose_model(provider, cfg["model"])

    temperature = prompt("Temperature", str(cfg["temperature"]))
    max_tokens = prompt("Max tokens", str(cfg["max_tokens"]))
    system = prompt("System instruction (optional)", str(cfg["system"]))

    try:
        temperature = float(temperature)
    except ValueError:
        temperature = DEFAULTS["temperature"]
    try:
        max_tokens = int(max_tokens)
    except ValueError:
        max_tokens = DEFAULTS["max_tokens"]

    cfg.update({
        "provider": provider,
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "system": system,
    })
    saved = save_config(cfg, path)

    print()
    print("Saved configuration:")
    print(json.dumps(cfg, indent=2, ensure_ascii=False))
    print(f"\nConfig file: {saved}")
    if provider == "opencode" and not is_available():
        print("Note: opencode CLI not found — install OpenCode to use cloud models.")
    return saved
