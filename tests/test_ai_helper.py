import pytest
from ai_helper import _payload_from_args, _postprocess, distributed_generate, _handle_generate


class TestPayloadFromArgs:
    def test_payload_from_args_basic(self) -> None:
        # Function expects positional args: prompt, max_new_tokens, history, system,
        # command_only, temperature, top_p, model, session, failover
        args = [
            "Hello world", "150", "history", "test system", "false",
            "0.7", "0.95", "gpt2", "session1", "false"
        ]
        payload = _payload_from_args(args)
        assert payload["prompt"] == "Hello world"
        assert payload["model"] == "gpt2"
        assert payload["system"] == "test system"
        assert payload["max_new_tokens"] == 150
        assert payload["temperature"] == 0.7
        assert payload["top_p"] == 0.95
        assert payload["history"] == "history"
        assert payload["session"] == "session1"
        assert payload["command_only"] is False
        assert payload["failover"] is False

    def test_payload_from_args_minimal(self) -> None:
        args = ["test"]
        payload = _payload_from_args(args)
        assert payload["prompt"] == "test"
        assert payload["max_new_tokens"] == 150  # default
        assert payload["temperature"] == 0.7  # default
        assert payload["top_p"] == 0.95  # default
        assert payload["model"] == ""
        assert payload["system"] == ""
        assert payload["history"] == ""
        assert payload["session"] == ""
        assert payload["command_only"] is False
        assert payload["failover"] is False


class TestPostprocess:
    def test_postprocess_basic(self) -> None:
        text = "Hello world"
        payload = {"prompt": "test", "model": "gpt2", "system": "test"}
        result = _postprocess(text, payload)
        assert "Hello world" in result


class TestDistributedGenerate:
    @pytest.mark.skip(reason="Requires running distributed node")
    def test_generate_local(self) -> None:
        result = distributed_generate(prompt="test", model="gpt2", system="test")
        # Should return a string
        assert isinstance(result, str)
        assert len(result) > 0

    @pytest.mark.skip(reason="Requires running distributed node")
    def test_generate_cloud(self) -> None:
        result = distributed_generate(prompt="test", model="gpt2", system="test")
        # Should return a string
        assert isinstance(result, str)
        assert len(result) > 0


class TestHandleGenerate:
    @pytest.mark.skip(reason="Requires running distributed node")
    def test_handle_generate_valid(self) -> None:
        args = ["--prompt", "test", "--model", "gpt2"]
        result = _handle_generate(args)
        assert result == 0

    @pytest.mark.skip(reason="Requires running distributed node")
    def test_handle_generate_invalid(self) -> None:
        args: list[str] = []
        result = _handle_generate(args)
        assert result != 0
