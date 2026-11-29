#!/usr/bin/env python3
"""AI engine backend for the `ai` CLI tool.

Runs a Hugging Face text-generation model locally via transformers.
Supports single-shot generation, chat history, command extraction,
token streaming, system prompts and JSON output.
"""

import argparse
import json
import sys

from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    TextIteratorStreamer,
    pipeline,
)

from ai_utils import (
    compose_prompt,
    extract_bash_command,
)

DEFAULT_MODEL = "Qwen/Qwen2.5-0.5B-Instruct"


def make_streamer(tokenizer):
    """Create a streamer compatible with both transformers 4.x and 5.x."""
    try:
        return TextIteratorStreamer(tokenizer, skip_prompt=True)
    except TypeError:
        return TextIteratorStreamer(tokenizer, skip_special_tokens=True)


def stream_generate(
    model_id: str,
    full_prompt: str,
    max_new_tokens: int,
    temperature: float,
    top_p: float,
) -> str:
    """Generate tokens and stream them to stdout as they arrive."""
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_id)
        lm = AutoModelForCausalLM.from_pretrained(model_id)
    except Exception as exc:  # noqa: BLE001
        print(f"Error: could not load model '{model_id}': {exc}", file=sys.stderr)
        raise SystemExit(1)

    streamer = make_streamer(tokenizer)
    inputs = tokenizer(full_prompt, return_tensors="pt")
    try:
        lm.generate(
            inputs["input_ids"],
            attention_mask=inputs["attention_mask"],
            max_new_tokens=max_new_tokens,
            do_sample=True,
            temperature=temperature,
            top_p=top_p,
            streamer=streamer,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"Error during generation: {exc}", file=sys.stderr)
        raise SystemExit(1)

    generated = ""
    for token in streamer:
        generated += token
        print(token, end="", flush=True)
    print()
    return generated


def generate_with_pipe(
    gen_pipe,
    full_prompt: str,
    max_new_tokens: int,
    temperature: float,
    top_p: float,
    strip_prompt: bool = True,
) -> str:
    """Generate text with an already-loaded pipeline (for the persistent server)."""
    result = gen_pipe(
        full_prompt,
        max_new_tokens=max_new_tokens,
        do_sample=True,
        temperature=temperature,
        top_p=top_p,
    )
    generated = result[0]["generated_text"]
    # Only strip when the model echoes the prompt at the START. Using `in`
    # could corrupt output if the prompt text happens to appear mid-answer.
    if strip_prompt and full_prompt and generated.startswith(full_prompt):
        generated = generated[len(full_prompt):]
    return generated


def load_pipeline(model_id: str):
    """Load a text-generation pipeline once (CPU-safe dtype)."""
    print(f"Loading model '{model_id}' ...", file=sys.stderr)
    try:
        return pipeline("text-generation", model=model_id, device=-1, torch_dtype="float32")
    except Exception as exc:  # noqa: BLE001
        print(f"Error: could not load model '{model_id}': {exc}", file=sys.stderr)
        raise SystemExit(1)


def generate_with_inputs(
    lm,
    inputs,
    max_new_tokens: int,
    temperature: float,
    top_p: float,
) -> str:
    """Generate from pre-tokenized inputs (used by the server's token cache)."""
    outputs = lm.generate(
        inputs["input_ids"],
        attention_mask=inputs.get("attention_mask"),
        max_new_tokens=max_new_tokens,
        do_sample=True,
        temperature=temperature,
        top_p=top_p,
        pad_token_id=getattr(lm.config, "pad_token_id", None),
    )
    seq = outputs[0]
    input_len = inputs["input_ids"].shape[-1]
    return lm.tokenizer.decode(seq[input_len:], skip_special_tokens=True) if hasattr(lm, "tokenizer") else str(seq)


def batch_generate(
    model_id: str,
    full_prompt: str,
    max_new_tokens: int,
    temperature: float,
    top_p: float,
) -> str:
    """Generate the whole response at once using the high-level pipeline."""
    gen_pipe = load_pipeline(model_id)
    try:
        return generate_with_pipe(
            gen_pipe, full_prompt, max_new_tokens, temperature, top_p
        )
    except Exception as exc:  # noqa: BLE001
        print(f"Error during generation: {exc}", file=sys.stderr)
        raise SystemExit(1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ai-engine",
        description="Generate text using a Hugging Face model.",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face model id")
    parser.add_argument("--prompt", required=True, help="The prompt to generate from")
    parser.add_argument("--max-new-tokens", type=int, default=150, help="Max new tokens")
    parser.add_argument("--temperature", type=float, default=0.8, help="Sampling temperature")
    parser.add_argument("--top-p", type=float, default=0.95, help="Top-p sampling")
    parser.add_argument("--history", default="", help="Conversation history")
    parser.add_argument("--system", default="", help="System instruction")
    parser.add_argument("--stream", action="store_true", help="Stream tokens live")
    parser.add_argument("--command-only", action="store_true", help="Output only a bash command")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    full_prompt = compose_prompt(
        args.prompt,
        system=args.system,
        history=args.history,
        command_only=args.command_only,
    )

    if args.stream and not args.json:
        generated = stream_generate(
            args.model, full_prompt, args.max_new_tokens, args.temperature, args.top_p
        )
    else:
        generated = batch_generate(
            args.model, full_prompt, args.max_new_tokens, args.temperature, args.top_p
        )

    if args.command_only:
        print(extract_bash_command(generated))
        return 0

    if args.json:
        print(
            json.dumps(
                {
                    "model": args.model,
                    "prompt": args.prompt,
                    "generated_text": generated.strip(),
                },
                ensure_ascii=False,
            )
        )
        return 0

    if not args.stream:
        print(generated.strip())
    return 0


if __name__ == "__main__":
    main()
