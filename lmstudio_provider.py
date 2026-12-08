"""LM Studio provider for ai-cli — local LLM server via LM Studio API.

LM Studio runs local models via an OpenAI-compatible REST API on localhost:1234.
No API key needed, fully local.

Usage:
    ai -m lmstudio/qwen2.5-1.5b-instruct "question"
    ai --provider lmstudio --model qwen2.5-3b-instruct "question"

Requires LM Studio running with "Start Server" enabled in settings.
"""

import json
import os
import urllib.error
import urllib.request

DEFAULT_URL = os.environ.get("AI_LMSTUDIO_URL", "http://127.0.0.1:1234/v1")
TIMEOUT = int(os.environ.get("AI_LMSTUDIO_TIMEOUT", "600"))


def _request(path: str, data: bytes | None = None, method: str = "GET") -> urllib.request.Request:
    url = f"{DEFAULT_URL}{path}"
    headers = {"Content-Type": "application/json"}
    return urllib.request.Request(url, data=data, headers=headers, method=method)


def is_available(timeout: float = 2.0) -> bool:
    """Check if LM Studio server is reachable."""
    try:
        with urllib.request.urlopen(_request("/models"), timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def list_models() -> list[str]:
    """Return list of available model IDs."""
    try:
        with urllib.request.urlopen(_request("/models"), timeout=5) as resp:
            data = json.loads(resp.read().decode())
            return [m["id"] for m in data.get("data", [])]
    except Exception:
        return []


def generate(
    prompt: str,
    model: str = "qwen2.5-1.5b-instruct",
    system: str = "",
    history: str = "",
    session: str = "",
    temperature: float = 0.7,
    top_p: float = 0.95,
    max_tokens: int = 300,
) -> str:
    """Generate text using LM Studio /v1/chat/completions (OpenAI-compatible)."""
    messages = []
    if history:
        for line in history.strip().split("\n"):
            if line.startswith("User: "):
                messages.append({"role": "user", "content": line[6:]})
            elif line.startswith("Assistant: "):
                messages.append({"role": "assistant", "content": line[11:]})

    if system:
        messages.insert(0, {"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
        "stream": False,
    }

    data = json.dumps(payload).encode()
    req = _request("/chat/completions", data=data, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            result = json.loads(resp.read().decode())
            choices = result.get("choices", [])
            if choices:
                return choices[0].get("message", {}).get("content", "")
            return ""
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        try:
            msg = json.loads(detail).get("error", {}).get("message", detail)
        except json.JSONDecodeError:
            msg = detail
        raise RuntimeError(f"LM Studio error {exc.code}: {msg}")
    except Exception as exc:
        raise RuntimeError(f"LM Studio request failed: {exc}")


def generate_stream(
    prompt: str,
    model: str = "qwen2.5-1.5b-instruct",
    system: str = "",
    history: str = "",
    temperature: float = 0.7,
    top_p: float = 0.95,
    max_tokens: int = 300,
    callback=None,
) -> str:
    """Generate with streaming callback."""
    messages = []
    if history:
        for line in history.strip().split("\n"):
            if line.startswith("User: "):
                messages.append({"role": "user", "content": line[6:]})
            elif line.startswith("Assistant: "):
                messages.append({"role": "assistant", "content": line[11:]})

    if system:
        messages.insert(0, {"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
        "stream": True,
    }

    data = json.dumps(payload).encode()
    req = _request("/chat/completions", data=data, method="POST")

    chunks = []
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            for line in resp:
                if not line:
                    continue
                line = line.decode().strip()
                if not line or not line.startswith("data: "):
                    continue
                if line == "data: [DONE]":
                    break
                try:
                    chunk = json.loads(line[6:])
                    delta = chunk.get("choices", [{}])[0].get("delta", {})
                    token = delta.get("content", "")
                    if token:
                        chunks.append(token)
                        if callback:
                            callback(token)
                except json.JSONDecodeError:
                    continue
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        raise RuntimeError(f"LM Studio error {exc.code}: {detail}")
    except Exception as exc:
        raise RuntimeError(f"LM Studio stream failed: {exc}")

    return "".join(chunks)


def main():
    import sys
    if len(sys.argv) < 2:
        print("Usage: lmstudio_provider.py <model> <prompt> [system]", file=sys.stderr)
        sys.exit(1)

    model = sys.argv[1]
    prompt = sys.argv[2] if len(sys.argv) > 2 else ""
    system = sys.argv[3] if len(sys.argv) > 3 else ""

    try:
        print(generate(prompt, model=model, system=system))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()