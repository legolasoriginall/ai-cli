"""Tests for ai_engine module."""
from unittest.mock import MagicMock, patch

import pytest


class TestDtypeFromEnv:
    @pytest.mark.skipif(True, reason="torch not installed in this environment")
    def test_default_float32(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            import torch
            with patch("ai_engine.torch", torch):
                from ai_engine import _dtype_from_env
                result = _dtype_from_env()
                assert result == torch.float32

    @pytest.mark.skipif(True, reason="torch not installed in this environment")
    def test_bfloat16_cuda(self) -> None:
        with patch.dict("os.environ", {"AI_DTYPE": "bfloat16"}, clear=True):
            import torch
            with patch("ai_engine.torch", torch):
                with patch("torch.cuda.is_available", return_value=True):
                    with patch("torch.cuda.is_bf16_supported", return_value=True):
                        from ai_engine import _dtype_from_env
                        result = _dtype_from_env()
                        assert result == torch.bfloat16

    @pytest.mark.skipif(True, reason="torch not installed in this environment")
    def test_float16_cuda(self) -> None:
        with patch.dict("os.environ", {"AI_DTYPE": "float16"}, clear=True):
            import torch
            with patch("ai_engine.torch", torch):
                with patch("torch.cuda.is_available", return_value=True):
                    from ai_engine import _dtype_from_env
                    result = _dtype_from_env()
                    assert result == torch.float16


class TestLocalModel:
    def setup_method(self) -> None:
        self.mock_tokenizer = MagicMock()
        self.mock_tokenizer.pad_token_id = None
        self.mock_tokenizer.eos_token = "<eos>"
        self.mock_tokenizer.chat_template = None
        self.mock_tokenizer.apply_chat_template = MagicMock(return_value="rendered")
        self.mock_tokenizer.__getitem__ = MagicMock(return_value=MagicMock())

        self.mock_model = MagicMock()
        self.mock_model.generation_config = MagicMock()

        from ai_engine import LocalModel
        self.lm = LocalModel(model=self.mock_model, tokenizer=self.mock_tokenizer)

    def test_pad_token_fallback(self) -> None:
        # pad_token falls back to eos_token when pad_token_id is None
        assert self.mock_tokenizer.pad_token == "<eos>"

    def test_render_uses_chat_template(self) -> None:
        self.mock_tokenizer.chat_template = "{{ messages }}"
        messages = [{"role": "user", "content": "hello"}]
        result = self.lm.render(messages)
        self.mock_tokenizer.apply_chat_template.assert_called_once()
        assert result == "rendered"

    def test_render_fallback(self) -> None:
        self.mock_tokenizer.chat_template = None
        messages = [{"role": "user", "content": "hello"}]
        result = self.lm.render(messages)
        assert "hello" in result

    def test_render_cache(self) -> None:
        self.mock_tokenizer.chat_template = "{{ messages }}"
        messages = [{"role": "user", "content": "hello"}]
        self.lm.render(messages)
        self.lm.render(messages)
        assert self.mock_tokenizer.apply_chat_template.call_count == 1


class TestMessagesToText:
    def test_basic_conversion(self) -> None:
        from ai_engine import messages_to_text
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ]
        result = messages_to_text(messages)
        assert "sys" in result
        assert "hi" in result
        assert "hello" in result


class TestLoadModel:
    @pytest.mark.skipif(True, reason="transformers not installed in this environment")
    def test_load_model_offline_not_cached(self) -> None:
        with patch.dict("os.environ", {"AI_OFFLINE": "1"}, clear=True):
            with patch("transformers.AutoTokenizer") as mock_tokenizer:
                mock_tokenizer.from_pretrained.side_effect = OSError("not cached")
                from ai_engine import load_model
                with pytest.raises(SystemExit) as exc:
                    load_model("some/model")
                assert exc.value.code == 1


class TestGenerateReply:
    def test_generate_reply_returns_string(self) -> None:
        mock_lm = MagicMock()
        mock_lm.tokenizer = None
        mock_lm.complete = MagicMock(return_value="generated text")
        
        from ai_engine import generate_reply
        result = generate_reply(mock_lm, "test prompt")
        assert result == "generated text"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])