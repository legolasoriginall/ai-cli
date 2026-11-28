#!/usr/bin/env python3
"""AI engine backend for the `ai` CLI tool.

Runs a Hugging Face text-generation model locally via transformers.
Supports single-shot generation and chat-style prompts with history.
Supports token streaming via TextIteratorStreamer.
"""

import argparse
import re
import sys

from transformers import AutoTokenizer, AutoModelForCausalLM, TextIteratorStreamer, pipeline


def extract_bash_command(text: str) -> str:
    m = re.search(r"```(?:bash)?[ \t]*\r?\n(.*?)```", text, re.S)
    if m:
        return m.group(1).strip()
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    return lines[-1].strip() if lines else text.strip()


def build_full_prompt(prompt: str, history: str) -> str:
    full_prompt = prompt
    if history and history.strip():
        full_prompt = f"{history}User: {prompt}\nAssistant:"
    return full_prompt


def stream_generate(model_id: str, full_prompt: str, max_new_tokens: int, temperature: float, top_p: float) -> str:
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    lm = AutoModelForCausalLM.from_pretrained(model_id)
    streamer = TextIteratorStreamer(tokenizer, skip_prompt=True)
    inputs = tokenizer(full_prompt, return_tensors="pt")
    lm.generate(
        inputs["input_ids"],
        attention_mask=inputs["attention_mask"],
        max_new_tokens=max_new_tokens,
        do_sample=True,
        temperature=temperature,
        top_p=top_p,
        streamer=streamer,
    )
    generated = ""
    for token in streamer:
        generated += token
        print(token, end="", flush=True)
    print()
    return generated


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="ai-engine",
        description="Generate text using a Hugging Face model.",
    )
    parser.add_argument(
        "--model",
        default="Qwen/Qwen2.5-0.5B-Instruct",
        help="Hugging Face model id (default: Qwen/Qwen2.5-0.5B-Instruct)",
    )
    parser.add_argument(
        "--prompt",
        required=True,
        help="The prompt to generate from",
    )
    parser.add_argument(
        "--max-new-tokens",
        type=int,
        default=150,
        help="Maximum number of new tokens to generate (default: 150)",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.8,
        help="Sampling temperature (default: 0.8)",
    )
    parser.add_argument(
        "--top-p",
        type=float,
        default=0.95,
        help="Top-p sampling (default: 0.95)",
    )
    parser.add_argument(
        "--history",
        default="",
        help="Optional conversation history (e.g. previous turns)",
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help="Stream tokens as they are generated",
    )
    parser.add_argument(
        "--command-only",
        action="store_true",
        help="Generate only a plain bash shell command (no explanation, no markdown)",
    )
    args = parser.parse_args()

    internal_prompt = args.prompt
    if args.command_only:
        internal_prompt = (
            "Output only a valid bash shell command as plain text "
            "(no explanation, no markdown, no quotes around it) that accomplishes this task: "
            + args.prompt
        )
    full_prompt = build_full_prompt(internal_prompt, args.history)

    if args.stream:
        generated = stream_generate(
            args.model,
            full_prompt,
            args.max_new_tokens,
            args.temperature,
            args.top_p,
        )
        # tokens were streamed inside stream_generate; nothing else to print
    else:
        print(f"Loading model '{args.model}' ...", file=sys.stderr)
        gen_pipe = pipeline(
            "text-generation",
            model=args.model,
            device=-1,
        )
        result = gen_pipe(
            full_prompt,
            max_new_tokens=args.max_new_tokens,
            do_sample=True,
            temperature=args.temperature,
            top_p=args.top_p,
        )
        generated = result[0]["generated_text"]
        if args.command_only:
            print(extract_bash_command(generated))
            return 0
        # Strip echoed prompt/history from the generated output
        if full_prompt and full_prompt in generated:
            generated = generated[len(full_prompt):]
        print(generated.strip())


if __name__ == "__main__":
    main()
