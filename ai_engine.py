#!/usr/bin/env python3
"""AI engine backend for the `ai` CLI tool.

Runs a Hugging Face text-generation model locally via transformers.

Design notes
------------
* Instruct models are prompted through ``tokenizer.apply_chat_template`` so
  system/user/assistant roles stay separated. The old ``"System: ... User: ..."``
  flat format made small models answer incoherently.
* One code path (`generate_reply`) is shared by single-shot generation and the
  persistent server, so behaviour never drifts between the two.
* Streaming emits tokens to stdout *and* returns them, which keeps `--stream`
  working with `--json` (previously the JSON branch silently disabled streaming).
* Prompt text is never echoed back to stdout, so `ai --json` / `--stream`
  output stays parseable.
"""

from ai_utils import (
    command_only_messages,
    extract_bash_command,
    history_messages,
)
import argparse
import hashlib
import json
import logging
import os
import queue
import re
import sys
import threading
import time
from collections.abc import Callable
from typing import Any, cast

LOGGER = logging.getLogger(__name__)


logger = logging.getLogger(__name__)

DEFAULT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"

# Small instruct models start drifting (and mixing languages) above ~0.7.
DEFAULT_TEMPERATURE = 0.7


# ---------------------------------------------------------------------------
# Model loading
# ---------------------------------------------------------------------------

def _dtype_from_env() -> Any:
    """Pick a compute dtype: float32 by default, bfloat16 for speed when safe.

    Imports torch lazily so that commands not needing the model (config, tools, etc.)
    don't pay the import cost.
    """
    try:
        import torch

        HAS_TORCH = True
    except ImportError:  # pragma: no cover - optional runtime dep
        torch = cast(Any, None)
        HAS_TORCH = False

    choice = os.environ.get("AI_DTYPE", "float32").lower()
    if not HAS_TORCH:
        # Without torch, we can only return the default dtype as a string
        # The caller (load_model) will handle the actual torch import
        return "float32"
    if choice in ("bfloat16", "bf16"):
        if torch.cuda.is_available():
            return torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float32
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as fh:
                flags = fh.read()
        except OSError:
            flags = ""
        # bf16 matmul is only fast with AMX / AVX512-BF16 hardware.
        if "amx_bf16" in flags or "avx512_bf16" in flags:
            return torch.bfloat16
        return torch.float32
    if choice in ("float16", "fp16") and torch.cuda.is_available():
        return torch.float16
    return torch.float32


class LocalModel:
    """Uniform wrapper around (AutoModel + AutoTokenizer) or a HF pipeline."""

    def __init__(
        self, model: Any = None, tokenizer: Any = None, pipe: Any = None
    ) -> None:
        self.model = model
        self.tokenizer = tokenizer
        self.pipe = pipe
        # Bounded render cache: identical message lists (common in REPL/server
        # loops re-sending fixed system+history prefixes) skip re-running the
        # chat template. Keyed by a digest of the serialized messages.
        self._render_cache: dict[str, str] = {}
        self._render_cache_lock = threading.Lock()
        if tokenizer is not None and model is not None:
            if tokenizer.pad_token_id is None:
                tokenizer.pad_token = tokenizer.eos_token if getattr(tokenizer, "eos_token", None) else "<pad>"
            if getattr(model, "generation_config", None) is not None:
                model.generation_config.pad_token_id = tokenizer.pad_token_id

    # -- prompting ---------------------------------------------------------
    def render(self, messages: list[dict[str, Any]]) -> str:
        key = hashlib.sha256(
            json.dumps(messages, sort_keys=True, default=str).encode()
        ).hexdigest()
        with self._render_cache_lock:
            cached = self._render_cache.get(key)
        if cached is not None:
            return cached
        rendered = self._render_uncached(messages)
        with self._render_cache_lock:
            if len(self._render_cache) >= 32:
                self._render_cache.pop(next(iter(self._render_cache)))
            self._render_cache[key] = rendered
        return rendered

    def _render_uncached(self, messages: list[dict[str, Any]]) -> str:
        if self.tokenizer is None:
            return messages_to_text(messages)
        if getattr(self.tokenizer, "chat_template", None):
            try:
                return cast(str, self.tokenizer.apply_chat_template(
                    messages, tokenize=False, add_generation_prompt=True
                ))
            except Exception:
                logger.debug("Chat template failed, falling back", exc_info=True)
        return messages_to_text(messages)

    # -- generation --------------------------------------------------------
    def prepare(
        self, messages: list[dict[str, Any]], max_new_tokens: int, temperature: float, top_p: float, streamer: Any = None  # noqa: E501
    ) -> tuple[Any, dict[str, Any]]:
        prompt = self.render(messages)
        kwargs: dict[str, Any] = {
            "max_new_tokens": max_new_tokens,
            "do_sample": temperature is not None and temperature > 0,
            "pad_token_id": self.tokenizer.pad_token_id,
        }
        if kwargs["do_sample"]:
            kwargs["temperature"] = temperature
            kwargs["top_p"] = top_p
            kwargs["top_k"] = 20
        if streamer is not None:
            kwargs["streamer"] = streamer
        inputs = self.tokenizer(prompt, return_tensors="pt")
        return inputs, kwargs

    def complete(self, messages: list[dict[str, Any]], max_new_tokens: int, temperature: float, top_p: float) -> str:
        if self.pipe is not None:
            result = self.pipe(
                messages_to_text(messages),
                max_new_tokens=max_new_tokens,
                do_sample=temperature > 0,
                temperature=max(temperature, 0.01),
                top_p=top_p,
                return_full_text=False,
            )
            text = result[0]["generated_text"]
            return _finalize(text if isinstance(text, str) else str(text))

        inputs, kwargs = self.prepare(messages, max_new_tokens, temperature, top_p)
        outputs = self.model.generate(**inputs, **kwargs)
        input_len = inputs["input_ids"].shape[-1]
        return _finalize(self.tokenizer.decode(outputs[0][input_len:], skip_special_tokens=True))


def offline_kwargs() -> dict[str, Any]:
    """Transformers flags that forbid reaching the network when AI_OFFLINE is set."""
    return (
        {"local_files_only": True}
        if os.environ.get("AI_OFFLINE", "").strip().lower() in ("1", "true", "yes")
        else {}
    )


def load_model(model_id: str, progress: bool = True) -> LocalModel:
    """Load a causal LM, preferring a plain AutoModel over the pipeline wrapper."""
    if progress:
        print(f"Loading model '{model_id}' ...", file=sys.stderr)

    from transformers import AutoModelForCausalLM, AutoTokenizer, pipeline

    only_local = offline_kwargs()
    dtype = _dtype_from_env()
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_id, **only_local)
        try:
            model = AutoModelForCausalLM.from_pretrained(model_id, dtype=dtype, **only_local)
        except TypeError:
            # transformers < 4.56 spells this kwarg `torch_dtype`.
            model = AutoModelForCausalLM.from_pretrained(model_id, torch_dtype=dtype, **only_local)
    except Exception:
        if only_local:
            LOGGER.exception(
                "AI_OFFLINE=1 and model '%s' is not cached locally.", model_id,
            )
            raise SystemExit(1)
        # Some architectures are only supported through transformers' own pipeline.
        try:
            return LocalModel(pipe=pipeline("text-generation", model=model_id, device=-1))
        except Exception as err:  # noqa: BLE001
            LOGGER.error("could not load model '%s': %s", model_id, err)
            raise SystemExit(1) from None
    cast(Any, model).eval()
    return LocalModel(model=model, tokenizer=tokenizer)


def load_pipeline(model_id: str) -> LocalModel:
    """Backwards-compatible alias: returns a LocalModel."""
    return load_model(model_id)


def messages_to_text(messages: list[dict[str, Any]]) -> str:
    """Flat rendering for tokenizers without a chat template or for pipelines."""
    parts: list[str] = []
    for msg in messages:
        role = msg.get("role", "user")
        content = str(msg.get("content", "")).strip()
        if not content:
            continue
        if role == "system":
            parts.append(f"System: {content}")
        elif role == "assistant":
            parts.append(f"Assistant: {content}")
        else:
            parts.append(f"User: {content}")
    parts.append("Assistant:")
    return "\n".join(parts)


def _finalize(text: str) -> str:
    """Strip reasoning blocks, chat control tokens and echoed role markers."""
    text = re.sub(r"<\|im_end\|>|<\|im_start\|>\w*|<\|endoftext\|>|<\|eot_id\|>", "", text)
    text = re.sub(r"^\s*\]\s*", "", text, flags=re.DOTALL)
    text = re.sub(r"^(Assistant|AI)\s*:\s*", "", text.strip())
    return text.strip()


# ---------------------------------------------------------------------------
# High-level generation (shared by CLI and server)
# ---------------------------------------------------------------------------

def generate_reply(
    model: LocalModel,
    prompt: str,
    system: str = "",
    history: str = "",
    max_new_tokens: int = 150,
    temperature: float = DEFAULT_TEMPERATURE,
    top_p: float = 0.95,
    command_only: bool = False,
    stream: Callable[[str], None] | None = None,
) -> str:
    """Generate a reply for `prompt`, optionally streaming chunks via `stream`.

    `stream` is called with `str` chunks and must not raise. Returns the final
    cleaned text (the extracted bash command when `command_only` is set).
    """
    messages: list[dict[str, Any]] = history_messages(history)
    if system and system.strip():
        messages.insert(0, {"role": "system", "content": system.strip()})
    if command_only:
        messages.extend(command_only_messages())
    messages.append({"role": "user", "content": prompt})

    if stream is None or getattr(model, "tokenizer", None) is None:
        text = model.complete(messages, max_new_tokens, temperature, top_p)
        if stream is not None:
            stream(text)
        return extract_bash_command(text) if command_only else text

    from transformers import TextIteratorStreamer

    streamer = TextIteratorStreamer(
        model.tokenizer, skip_prompt=True, skip_special_tokens=True
    )
    inputs, kwargs = model.prepare(
        messages, max_new_tokens, temperature, top_p, streamer=streamer
    )
    worker: threading.Thread = threading.Thread(
        target=model.model.generate, kwargs={**inputs, **kwargs}, daemon=True
    )
    worker.start()

    chunks: list[str] = []
    for piece in streamer:
        if not piece:
            continue
        chunks.append(piece)
        stream(piece)
    worker.join()

    text = _finalize("".join(chunks))
    return extract_bash_command(text) if command_only else text


def embed_texts(model: Any, texts: list[str]) -> list[list[float]]:
    """Embed texts with a loaded model. Returns L2-normalized vectors.

    Prefers an explicit ``embeddings``/``encode`` method on the model
    (used by pipeline/remote wrappers and tests); otherwise runs the
    HF forward pass and mean-pools the last hidden state over the
    attention mask.
    """
    encode = getattr(model, "embeddings", None) or getattr(model, "encode", None)
    if callable(encode):
        vectors = encode(texts)
        return [[float(x) for x in vector] for vector in vectors]
    tokenizer = getattr(model, "tokenizer", None)
    base = getattr(model, "model", None)
    if tokenizer is None or base is None:
        raise RuntimeError(
            "model does not support embeddings (no encode method or HF tokenizer/model pair)"
        )
    try:
        import torch

        HAS_TORCH = True
    except ImportError:  # pragma: no cover - optional runtime dep
        torch = cast(Any, None)
        HAS_TORCH = False

    if not HAS_TORCH:
        raise RuntimeError("torch is required for embeddings but not installed")
    with torch.no_grad():
        encoded = tokenizer(
            texts, padding=True, truncation=True,
            return_tensors="pt", return_attention_mask=True,
        )
        hidden = base(**encoded).last_hidden_state
        mask = encoded["attention_mask"].unsqueeze(-1).to(hidden.dtype)
        summed = (hidden * mask).sum(dim=1)
        counts = mask.sum(dim=1).clamp(min=1e-9)
        vectors = torch.nn.functional.normalize(summed / counts, p=2, dim=1)
    return [[float(x) for x in row] for row in vectors.tolist()]


# ---------------------------------------------------------------------------
# Compatibility helpers (older modules and tests import these)
# ---------------------------------------------------------------------------

def make_streamer(tokenizer: Any) -> Any:
    """Create a streamer compatible with both transformers 4.x and 5.x.

    Lazy import to avoid transformers import at module level.
    """
    from transformers import TextIteratorStreamer

    return TextIteratorStreamer(tokenizer, skip_prompt=True, skip_special_tokens=True)


def generate_with_pipe(
    gen_pipe: Any,
    full_prompt: str,
    max_new_tokens: int,
    temperature: float,
    top_p: float,
    strip_prompt: bool = True,
) -> str:
    """Generate text with an already-loaded pipeline object."""
    result = gen_pipe(
        full_prompt,
        max_new_tokens=max_new_tokens,
        do_sample=temperature > 0,
        temperature=max(temperature, 0.01),
        top_p=top_p,
    )
    generated = cast(str, result[0]["generated_text"])
    if strip_prompt and full_prompt and generated.startswith(full_prompt):
        generated = generated[len(full_prompt):]
    return generated


def batch_generate(
    model_id: str,
    full_prompt: str,
    max_new_tokens: int,
    temperature: float,
    top_p: float,
) -> str:
    """One-shot generation for callers that only have a prompt string."""
    model = load_model(model_id, progress=False)
    return model.complete(
        [{"role": "user", "content": full_prompt}], max_new_tokens, temperature, top_p
    )


def batch_generate_with_timeout(
    model_id: str,
    full_prompt: str,
    max_new_tokens: int,
    temperature: float,
    top_p: float,
    timeout: float,
) -> str:
    """``batch_generate`` that fails instead of hanging the calling CLI.

    A local model can stall inside native code where signals cannot interrupt
    it. A daemon worker plus a one-slot queue keeps the process responsive:
    the caller gets a normal exception, the autopilot records a failed step,
    and the user can retry with ``--free``. The worker is deliberately a raw
    daemon thread — a ``ThreadPoolExecutor`` would join it at interpreter exit
    and hang the process anyway.
    """
    answers: queue.Queue[tuple[bool, str]] = queue.Queue(maxsize=1)

    def worker() -> None:
        try:
            answers.put((
                True,
                batch_generate(model_id, full_prompt, max_new_tokens, temperature, top_p),
            ))
        except BaseException as exc:  # noqa: BLE001 - forward every failure to the caller
            answers.put((False, str(exc)))

    worker_thread: threading.Thread = threading.Thread(
        target=worker, daemon=True, name="ai-local-generation"
    )
    worker_thread.start()
    try:
        ok, value = answers.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError(
            f"local model did not answer within {timeout}s; retry with --free"
        ) from None
    if not ok:
        raise RuntimeError(value)
    return value


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ai-engine",
        description="Generate text using a Hugging Face model.",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face model id")
    parser.add_argument("--prompt", required=True, help="The prompt to generate from")
    parser.add_argument("--max-new-tokens", type=int, default=150, help="Max new tokens")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE, help="Sampling temperature")
    parser.add_argument("--top-p", type=float, default=0.95, help="Top-p sampling")
    parser.add_argument("--history", default="", help="Conversation history")
    parser.add_argument("--system", default="", help="System instruction")
    parser.add_argument("--stream", action="store_true", help="Stream tokens live")
    parser.add_argument("--command-only", action="store_true", help="Output only a bash command")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    started = time.time()
    model = load_model(args.model)

    def stream_to_stdout(chunk: str) -> None:
        print(chunk, end="", flush=True)

    # Streaming works with and without --json; the JSON envelope is printed last.
    stream_cb = stream_to_stdout if (args.stream and sys.stdout.isatty()) else None
    text = generate_reply(
        model,
        args.prompt,
        system=args.system,
        history=args.history,
        max_new_tokens=args.max_new_tokens,
        temperature=args.temperature,
        top_p=args.top_p,
        command_only=args.command_only,
        stream=stream_cb,
    )

    if stream_cb is not None and not args.json:
        print()
        return 0

    if args.json:
        payload = {
            "model": args.model,
            "prompt": args.prompt,
            "generated_text": text,
            "elapsed_seconds": round(time.time() - started, 2),
        }
        if args.command_only:
            payload["command"] = text
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
