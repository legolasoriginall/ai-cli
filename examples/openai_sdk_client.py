#!/usr/bin/env python3
"""Talk to a free-LLM router (freellmapi) through the official OpenAI SDK.

The router exposes an OpenAI-compatible endpoint, so any OpenAI SDK client
works unchanged — only ``base_url`` and ``api_key`` differ. The router then
picks the concrete upstream model itself and reports the choice back in the
``x-routed-via`` response header.

Usage
-----
    pip install openai
    python examples/openai_sdk_client.py
    python examples/openai_sdk_client.py "Explain FTS5 in one sentence."
    python examples/openai_sdk_client.py --model auto:smart "hi"
    python examples/openai_sdk_client.py --stream "count to five"

Environment overrides
---------------------
    FREELLMAPI_BASE_URL   default http://localhost:3001/v1
    FREELLMAPI_API_KEY    default freellmapi-your-unified-key
    FREELLMAPI_MODEL      default auto

Model aliases understood by the router
--------------------------------------
    auto          let the router pick
    auto:fast     prefer the cheapest/fastest upstream
    auto:smart    prefer the strongest upstream
    <profile>     a named routing profile
    <model id>    pin one concrete model
"""

from __future__ import annotations

import argparse
import os
import sys

DEFAULT_BASE_URL = "http://localhost:3001/v1"
DEFAULT_API_KEY = "freellmapi-your-unified-key"
DEFAULT_MODEL = "auto"
DEFAULT_PROMPT = "Summarise the fall of Rome in one sentence."
DEFAULT_TIMEOUT = 60.0


def build_client(base_url: str, api_key: str, timeout: float = DEFAULT_TIMEOUT):
    """Create an OpenAI client pointed at the router.

    Raises a friendly SystemExit when the SDK is not installed, so the example
    stays runnable in a checkout that never installed the optional dependency.
    """
    try:
        from openai import OpenAI
    except ImportError:  # pragma: no cover - depends on the local env
        sys.exit(
            "The openai package is required for this example.\n"
            "Install it with:  pip install openai"
        )
    return OpenAI(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=2)


def complete_once(client, model: str, prompt: str) -> None:
    """Send one non-streaming request and print the reply plus the route."""
    response = client.chat.completions.with_raw_response.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
    )
    completion = response.parse()

    print(completion.choices[0].message.content)
    print("Routed via:", response.headers.get("x-routed-via") or "<not reported>")
    if completion.usage is not None:
        print(
            "Tokens:",
            f"prompt={completion.usage.prompt_tokens}",
            f"completion={completion.usage.completion_tokens}",
        )


def complete_streaming(client, model: str, prompt: str) -> None:
    """Stream tokens as they arrive, then report which upstream served them."""
    stream = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        stream=True,
    )
    for chunk in stream:
        if not chunk.choices:
            continue
        piece = chunk.choices[0].delta.content
        if piece:
            print(piece, end="", flush=True)
    print()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Query a freellmapi router with the OpenAI SDK.",
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        default=DEFAULT_PROMPT,
        help=f"prompt to send (default: {DEFAULT_PROMPT!r})",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("FREELLMAPI_MODEL", DEFAULT_MODEL),
        help="auto, auto:fast, auto:smart, a profile name, or a model id",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("FREELLMAPI_BASE_URL", DEFAULT_BASE_URL),
        help=f"router base URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("FREELLMAPI_API_KEY", DEFAULT_API_KEY),
        help="unified router key (default: the public placeholder key)",
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help="stream tokens instead of waiting for the whole reply",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"per-request timeout in seconds (default: {DEFAULT_TIMEOUT:g})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    client = build_client(args.base_url, args.api_key, args.timeout)

    try:
        if args.stream:
            complete_streaming(client, args.model, args.prompt)
        else:
            complete_once(client, args.model, args.prompt)
    except Exception as exc:  # noqa: BLE001 - surface any SDK/transport error
        print(f"Request failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        # Release the HTTP connection pool explicitly: a short-lived script
        # otherwise leaves sockets open until interpreter shutdown.
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
