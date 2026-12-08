"""Ollama provider for ai-cli — local LLM server via Ollama API.

Ollama runs local models via a REST API on localhost:11434.
No API key needed, fully local.

Usage:
    ai -m ollama/qwen2.5:1.5b "question"
    ai --provider ollama --model qwen2.5:3b "question"

Requires Ollama running: `ollama serve`
"""

import json
import os
import urllib.error
import urllib.request

DEFAULT_URL = os.environ.get("AI_OLLAMA_URL", "http://127.0.0.1:11434")
TIMEOUT = int(os.environ.get("AI_OLLAMA_TIMEOUT", "600"))


def _request(path: str, data: bytes | None = None, method: str = "GET") -> urllib.request.Request:
    url = f"{DEFAULT_URL}{path}"
    headers = {"Content-Type": "application/json"}
    return urllib.request.Request(url, data=data, headers=headers, method=method)


def is_available(timeout: float = 2.0) -> bool:
    """Check if Ollama server is reachable."""
    try:
        with urllib.request.urlopen(_request("/api/tags"), timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def list_models() -> list[str]:
    """Return list of available model names."""
    try:
        with urllib.request.urlopen(_request("/api/tags"), timeout=5) as resp:
            data = json.loads(resp.read().decode())
            return [m["name"] for m in data.get("models", [])]
    except Exception:
        return []


def generate(
    prompt: str,
    model: str = "qwen2.5:1.5b",
    system: str = "",
    history: str = "",
    session: str = "",
    temperature: float = 0.7,
    top_p: float = 0.95,
    max_tokens: int = 300,
) -> str:
    """Generate text using Ollama /api/generate."""
    # Build messages from history + system + prompt
    messages = []
    if history:
        # Parse simple "User: ...\nAssistant: ..." format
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
        "stream": False,
        "options": {
            "temperature": temperature,
            "top_p": top_p,
            "num_predict": max_tokens,
        },
    }

    data = json.dumps(payload).encode()
    req = _request("/api/chat", data=data, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            result = json.loads(resp.read().decode())
            return result.get("message", {}).get("content", "")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        try:
            msg = json.loads(detail).get("error", detail)
        except json.JSONDecodeError:
            msg = detail
        raise RuntimeError(f"Ollama error {exc.code}: {msg}")
    except Exception as exc:
        raise RuntimeError(f"Ollama request failed: {exc}")


def generate_stream(
    prompt: str,
    model: str = "qwen2.5:1.5b",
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
        "model": prompt,  # ollama uses "model" for /api/generate
        "prompt": prompt,
        "system": system,
        "stream": True,
        "options": {
            "temperature": temperature,
            "top_p": top_p,
            "num_predict": max_tokens,
        },
    }

    # Note: Ollama's /api/generate uses "prompt" not "messages"
    # For chat use /api/chat with "messages"
    data = json.dumps(payload).encode()
    req = _request("/api/generate", data=data, method="POST")

    chunks = []
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            for line in resp:
                if not line:
                    continue
                try:
                    chunk = json.loads(line.decode())
                    token = chunk.get("response", "")
                    if token:
                        chunks.append(token)
                        if callback:
                            callback(token)
                except json.JSONDecodeError:
                    continue
                if chunk.get("done"):
                    break
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        raise RuntimeError(f"Ollama error {exc.code}: {detail}")
    except Exception as exc:
        raise RuntimeError(f"Ollama stream failed: {exc}")

    return "".join(chunks)


def main():
    import sys
    if len(sys.argv) < 2:
        print("Usage: ollama_provider.py <model> <prompt> [system]", file=sys.stderr)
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