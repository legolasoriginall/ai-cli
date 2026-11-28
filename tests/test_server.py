import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_client  # noqa: E402
from ai_engine import generate_with_pipe  # noqa: E402


class FakePipeline:
    """Minimal pipeline stub for testing the shared generation helper."""

    def __call__(self, prompt, **kwargs):
        return [{"generated_text": prompt + " RESPONSE"}]


def test_server_url_default():
    old = os.environ.pop("AI_SERVER_URL", None)
    try:
        assert ai_client.server_url() == "http://127.0.0.1:8787"
    finally:
        if old is not None:
            os.environ["AI_SERVER_URL"] = old


def test_server_url_from_env():
    old = os.environ.get("AI_SERVER_URL")
    os.environ["AI_SERVER_URL"] = "http://127.0.0.1:9999/"
    try:
        assert ai_client.server_url() == "http://127.0.0.1:9999"
    finally:
        if old is None:
            os.environ.pop("AI_SERVER_URL", None)
        else:
            os.environ["AI_SERVER_URL"] = old


def test_is_running_when_server_absent():
    old = os.environ.get("AI_SERVER_URL")
    os.environ["AI_SERVER_URL"] = "http://127.0.0.1:1"
    try:
        assert ai_client.is_running(timeout=0.2) is False
    finally:
        if old is None:
            os.environ.pop("AI_SERVER_URL", None)
        else:
            os.environ["AI_SERVER_URL"] = old


def test_generate_with_pipe_strips_prompt():
    text = generate_with_pipe(
        FakePipeline(), "hello", max_new_tokens=10, temperature=0.8, top_p=0.95
    )
    assert text.strip() == "RESPONSE"


def test_generate_with_pipe_keeps_prompt_when_disabled():
    text = generate_with_pipe(
        FakePipeline(),
        "hello",
        max_new_tokens=10,
        temperature=0.8,
        top_p=0.95,
        strip_prompt=False,
    )
    assert text.strip() == "hello RESPONSE"
