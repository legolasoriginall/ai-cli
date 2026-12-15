"""Tests for distributed_ai.multimodal (engine/client flow, media stubs, lazy imports)."""

import asyncio
import base64
import importlib.util
from collections.abc import Coroutine
from pathlib import Path
from typing import Any, TypeVar

import pytest

from distributed_ai.multimodal import (
    MediaFile,
    MediaProcessor,
    ModalityType,
    MultiModalClient,
    MultiModalInferenceEngine,
    MultiModalInput,
    decode_image_base64,
    download_image,
    encode_image_base64,
    generate_image,
    generate_speech,
    infer_multimodal_sync,
    quick_multimodal_infer,
    stream_infer_multimodal,
    transcribe_audio,
)

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
HAS_PIL = importlib.util.find_spec("PIL") is not None
HAS_LIBROSA = importlib.util.find_spec("librosa") is not None
HAS_SF = importlib.util.find_spec("soundfile") is not None
HAS_CV2 = importlib.util.find_spec("cv2") is not None

_T = TypeVar("_T")


def _run(coro: Coroutine[Any, Any, _T]) -> _T:
    return asyncio.run(coro)


def _media(modality: ModalityType, path: str = "/tmp/x") -> MediaFile:
    return MediaFile(
        file_id="id-1",
        modality=modality,
        format="png" if modality is ModalityType.IMAGE else "wav",
        file_path=path,
        file_size=10,
        mime_type="image/png" if modality is ModalityType.IMAGE else "audio/wav",
    )


class TestEngineFlow:
    def test_infer_text_only(self, tmp_path: Path) -> None:
        engine = MultiModalInferenceEngine(media_processor=MediaProcessor(str(tmp_path)))
        result = _run(engine.infer(MultiModalInput(text="hello world")))
        assert "hello world" in result.text
        assert result.tokens == len(result.text.split())
        assert result.latency_ms >= 0
        assert result.modality_outputs[ModalityType.TEXT] == result.text
        assert result.metadata["images_processed"] == 0

    def test_infer_with_preprocessed_media(self, tmp_path: Path) -> None:
        engine = MultiModalInferenceEngine(media_processor=MediaProcessor(str(tmp_path)))
        image = _media(ModalityType.IMAGE, "/tmp/img.png")
        audio = _media(ModalityType.AUDIO, "/tmp/aud.wav")
        result = _run(engine.infer(MultiModalInput(text="describe", images=[image], audio=[audio])))
        assert "[Images: 1 image(s)]" in result.text
        assert "[Audio: 1 audio file(s)]" in result.text
        assert result.modality_outputs[ModalityType.IMAGE] == ["/tmp/img.png"]
        assert result.generated_media == [image, audio]
        assert result.metadata["images_processed"] == 1
        assert result.metadata["audio_processed"] == 1

    def test_build_prompt_counts(self, tmp_path: Path) -> None:
        engine = MultiModalInferenceEngine(media_processor=MediaProcessor(str(tmp_path)))
        prompt = engine._build_prompt(
            "hi",
            [_media(ModalityType.IMAGE)],
            [],
            [_media(ModalityType.VIDEO, "/tmp/v.mp4")],
        )
        assert prompt.startswith("hi")
        assert "[Images: 1 image(s)]" in prompt
        assert "[Video: 1 video(s)]" in prompt


class TestClientFlow:
    def test_client_infer_text(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        # Point the client's engine cache at tmp_path to avoid writing ./cache.
        import distributed_ai.multimodal as mm

        original_init = mm.MultiModalInferenceEngine.__init__

        def patched(self: Any, model_id: str = "llava:7b", device: str = "auto", media_processor: Any = None) -> None:
            original_init(self, model_id, device, MediaProcessor(str(tmp_path)))

        monkeypatch.setattr(mm.MultiModalInferenceEngine, "__init__", patched)
        client = MultiModalClient()
        result = _run(client.infer(text="what is this?"))
        assert "what is this?" in result.text

    def test_quick_and_sync_and_stream(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import distributed_ai.multimodal as mm

        original_init = mm.MultiModalInferenceEngine.__init__

        def patched(self: Any, model_id: str = "llava:7b", device: str = "auto", media_processor: Any = None) -> None:
            original_init(self, model_id, device, MediaProcessor(str(tmp_path)))

        monkeypatch.setattr(mm.MultiModalInferenceEngine, "__init__", patched)

        result = _run(quick_multimodal_infer("ping"))
        assert "ping" in result.text

        sync_result = infer_multimodal_sync("pong")
        assert "pong" in sync_result.text

        async def collect() -> list[Any]:
            return [item async for item in stream_infer_multimodal("stream me")]

        streamed = _run(collect())
        assert len(streamed) == 1
        assert "stream me" in streamed[0].text


class TestMediaProcessorStubs:
    def test_load_image_requires_pillow(self, tmp_path: Path) -> None:
        processor = MediaProcessor(str(tmp_path))
        if HAS_PIL:
            pytest.skip("Pillow is installed in this environment")
        with pytest.raises(ImportError, match="Pillow"):
            _run(processor.load_image(b"not-an-image"))

    def test_load_audio_requires_librosa(self, tmp_path: Path) -> None:
        processor = MediaProcessor(str(tmp_path))
        if HAS_LIBROSA:
            pytest.skip("librosa is installed in this environment")
        with pytest.raises(ImportError, match="librosa"):
            _run(processor.load_audio(b"not-audio"))

    def test_load_video_requires_cv2(self, tmp_path: Path) -> None:
        processor = MediaProcessor(str(tmp_path))
        if HAS_CV2:
            pytest.skip("opencv is installed in this environment")
        with pytest.raises(ImportError, match="opencv"):
            _run(processor.load_video(str(tmp_path / "v.mp4")))


@pytest.mark.skipif(not HAS_PIL, reason="requires Pillow (pip install -e .[multimodal])")
class TestRealImage:
    def test_load_image_bytes_and_resize(self, tmp_path: Path) -> None:
        import io

        from PIL import Image

        image = Image.new("RGB", (8, 6), color=(255, 0, 0))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        result = _run(MediaProcessor(str(tmp_path)).load_image(buffer.getvalue(), max_size=(4, 4)))
        assert result.modality is ModalityType.IMAGE
        assert result.format == "png"
        assert result.width == 8
        assert result.height == 6
        assert result.file_size > 0
        assert Path(result.file_path).exists()

    def test_load_image_from_path(self, tmp_path: Path) -> None:
        from PIL import Image

        src = tmp_path / "src.png"
        Image.new("RGB", (5, 5), color=(0, 255, 0)).save(src, format="PNG")
        result = _run(MediaProcessor(str(tmp_path / "cache")).load_image(str(src)))
        assert result.modality is ModalityType.IMAGE
        assert result.width == 5
        assert result.metadata["mode"] == "RGB"


@pytest.mark.skipif(
    not (HAS_LIBROSA and HAS_SF), reason="requires librosa+soundfile (pip install -e .[multimodal])"
)
class TestRealAudio:
    def test_load_audio_wav(self, tmp_path: Path) -> None:
        import numpy as np
        import soundfile as sf

        src = tmp_path / "tone.wav"
        sf.write(str(src), np.zeros(16000, dtype="float32"), 16000)
        result = _run(MediaProcessor(str(tmp_path / "cache")).load_audio(str(src)))
        assert result.modality is ModalityType.AUDIO
        assert result.format == "wav"
        assert result.sample_rate == 16000
        assert result.channels_audio == 1
        assert result.duration_seconds == pytest.approx(1.0, abs=0.1)
        assert Path(result.file_path).exists()


@pytest.mark.skipif(not HAS_CV2, reason="requires opencv (pip install -e .[multimodal])")
class TestRealVideo:
    def test_load_video_extracts_frames(self, tmp_path: Path) -> None:
        import cv2
        import numpy as np

        src = tmp_path / "clip.mp4"
        writer = cv2.VideoWriter(
            str(src), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (16, 12)
        )
        assert writer.isOpened()
        for i in range(20):
            writer.write(np.full((12, 16, 3), i * 10, dtype="uint8"))
        writer.release()

        result = _run(MediaProcessor(str(tmp_path / "cache")).load_video(str(src), max_frames=5))
        assert result.modality is ModalityType.VIDEO
        assert result.format == "mp4"
        assert result.width == 16
        assert result.height == 12
        assert result.metadata["extracted_frames"] >= 1
        assert result.metadata["frame_paths"]
        assert all(Path(p).exists() for p in result.metadata["frame_paths"])


class TestUtilities:
    def test_encode_decode_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "img.bin"
        path.write_bytes(b"\x89PNG\r\n")
        encoded = encode_image_base64(str(path))
        assert base64.b64decode(encoded) == b"\x89PNG\r\n"
        assert decode_image_base64(encoded) == b"\x89PNG\r\n"
        out = tmp_path / "out.bin"
        assert decode_image_base64(encoded, str(out)) == str(out)
        assert out.read_bytes() == b"\x89PNG\r\n"

    def test_transcribe_and_generate_placeholders(self, tmp_path: Path) -> None:
        assert _run(transcribe_audio("clip.wav")) == "[Transcription of clip.wav]"
        speech_path = str(tmp_path / "speech.wav")
        assert _run(generate_speech("hello", output_path=speech_path)) == speech_path
        assert Path(speech_path).read_bytes() == b"dummy_audio_data"
        assert base64.b64decode(_run(generate_speech("hello"))) == b"dummy_audio_data"

        image_path = str(tmp_path / "img.png")
        assert _run(generate_image("a cat", output_path=image_path)) == image_path
        assert base64.b64decode(_run(generate_image("a cat"))) == b"dummy_image_data"

    def test_download_image_requires_aiohttp(self) -> None:
        import distributed_ai.multimodal as mm

        if HAS_AIOHTTP and getattr(mm, "aiohttp", None) is not None:
            pytest.skip("aiohttp is installed in this environment")
        with pytest.raises(ImportError, match="aiohttp"):
            _run(download_image("http://127.0.0.1:9/x.png"))
