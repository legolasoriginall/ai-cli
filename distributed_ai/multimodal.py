"""
Multi-Modal Support for Distributed AI Network

Provides support for image, audio, and video processing capabilities
in the distributed AI network.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, AsyncGenerator, Union, cast
from typing import BinaryIO
import hashlib
import time

try:
    import aiofiles
    import aiohttp
except ImportError:  # pragma: no cover - exercised only without the extras
    aiofiles = cast(Any, None)
    aiohttp = cast(Any, None)

logger = logging.getLogger(__name__)


class ModalityType(Enum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    DOCUMENT = "document"


class ImageFormat(Enum):
    JPEG = "jpeg"
    PNG = "png"
    WEBP = "webp"
    GIF = "gif"
    BMP = "bmp"
    TIFF = "tiff"


class AudioFormat(Enum):
    WAV = "wav"
    MP3 = "mp3"
    FLAC = "flac"
    OGG = "ogg"
    M4A = "m4a"


class VideoFormat(Enum):
    MP4 = "mp4"
    WEBM = "webm"
    AVI = "avi"
    MOV = "mov"
    MKV = "mkv"


@dataclass
class MediaFile:
    """Represents a media file"""
    file_id: str
    modality: ModalityType
    format: str
    file_path: str
    file_size: int
    mime_type: str
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    # Image specific
    width: int | None = None
    height: int | None = None
    channels: int = 3

    # Audio specific
    duration_seconds: float | None = None
    sample_rate: int | None = None
    channels_audio: int | None = None

    # Video specific
    duration_video: float | None = None
    fps: float | None = None
    codec: str | None = None


@dataclass
class MultiModalInput:
    """Input for multi-modal inference"""
    text: str | None = None
    images: list[str | bytes | Path | MediaFile] = field(default_factory=list)
    audio: list[str | bytes | Path | MediaFile] = field(default_factory=list)
    videos: list[str | bytes | Path | MediaFile] = field(default_factory=list)
    documents: list[str | bytes | Path | MediaFile] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class MultiModalResult:
    """Result from multi-modal inference"""
    text: str
    tokens: int
    latency_ms: float
    modality_outputs: dict[ModalityType, Any] = field(default_factory=dict)
    generated_media: list[MediaFile] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class MediaProcessor:
    """
    Processes media files for multi-modal inference.
    Handles loading, preprocessing, and format conversion.
    """

    MAX_IMAGE_SIZE = 2048 * 2048  # 4MP max
    MAX_AUDIO_DURATION = 300  # 5 minutes
    MAX_VIDEO_DURATION = 600  # 10 minutes

    SUPPORTED_IMAGE_FORMATS = {fmt.value for fmt in ImageFormat}
    SUPPORTED_AUDIO_FORMATS = {fmt.value for fmt in AudioFormat}
    SUPPORTED_VIDEO_FORMATS = {fmt.value for fmt in VideoFormat}

    def __init__(self, cache_dir: str = "./cache/media"):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    async def load_image(
        self,
        source: Union[str, bytes, Path, BinaryIO],
        max_size: tuple[int, int] | None = None,
        convert_format: ImageFormat | None = None
    ) -> MediaFile:
        """Load and preprocess an image"""
        try:
            from PIL import Image
        except ImportError:
            raise ImportError("Pillow required for image processing: pip install Pillow")

        img, file_path = await self._open_image_source(source, Image)

        # Get image info
        width, height = img.size
        format = img.format or "PNG"
        mode = img.mode

        img, format = self._prepare_image(img, format, max_size, convert_format, Image)

        # Save to cache if needed
        file_id = hashlib.sha256(f"{time.time()}{str(source)}".encode()).hexdigest()[:16]
        cache_path = self.cache_dir / f"{file_id}.{format.lower()}"
        img.save(cache_path, format=format)

        file_size = cache_path.stat().st_size

        return MediaFile(
            file_id=hashlib.sha256(f"{time.time()}{str(source)}".encode()).hexdigest()[:16],
            modality=ModalityType.IMAGE,
            format=format.lower(),
            file_path=str(cache_path),
            file_size=file_size,
            mime_type=f"image/{format.lower()}",
            width=width,
            height=height,
            channels=len(mode) if mode else 3,
            metadata={
                "original_format": format,
                "mode": mode
            }
        )

    @staticmethod
    async def _open_image_source(
        source: Union[str, bytes, Path, BinaryIO],
        image_cls: Any
    ) -> tuple[Any, str | None]:
        # Load image
        if isinstance(source, str) and source.startswith(("http://", "https://")):
            if aiohttp is None:
                raise ImportError(
                    "URL image loading requires aiohttp; "
                    "install with: pip install -e .[distributed]"
                )
            # Download from URL
            async with aiohttp.ClientSession() as session:
                async with session.get(source) as resp:
                    data = await resp.read()
            img = image_cls.open(io.BytesIO(data))
            file_path = None
        elif isinstance(source, (str, Path)):
            file_path = str(source)
            img = image_cls.open(file_path)
        elif isinstance(source, bytes):
            img = image_cls.open(io.BytesIO(source))
            file_path = None
        elif isinstance(source, BinaryIO):
            img = image_cls.open(source)
            file_path = None
        else:
            raise ValueError(f"Unsupported image source type: {type(source)}")
        return img, file_path

    @staticmethod
    def _prepare_image(
        img: Any,
        format: str,
        max_size: tuple[int, int] | None,
        convert_format: ImageFormat | None,
        image_cls: Any
    ) -> tuple[Any, str]:
        # Resize if needed
        if max_size:
            img.thumbnail(max_size, image_cls.Resampling.LANCZOS)

        # Convert format if requested
        if convert_format and format.upper() != convert_format.value.upper():
            # Save to buffer and reload
            buffer = io.BytesIO()
            img.save(buffer, format=convert_format.value.upper())
            buffer.seek(0)
            img = image_cls.open(buffer)
            format = convert_format.value.upper()
        return img, format

    async def load_audio(
        self,
        source: Union[str, bytes, Path, BinaryIO],
        target_sr: int = 16000,
        mono: bool = True
    ) -> MediaFile:
        """Load and preprocess audio"""
        try:
            import librosa
        except ImportError:
            raise ImportError("librosa required for audio processing: pip install librosa")

        audio_data, sr, file_path = await self._load_audio_source(source, librosa, target_sr, mono)
        audio_data, duration, channels = self._preprocess_audio(audio_data, sr, librosa, target_sr, mono)
        file_id, cache_path, file_size = self._write_audio_cache(source, audio_data, target_sr)

        return MediaFile(
            file_id=file_id,
            modality=ModalityType.AUDIO,
            format="wav",
            file_path=str(cache_path),
            file_size=file_size,
            mime_type="audio/wav",
            duration_seconds=duration,
            sample_rate=target_sr,
            channels_audio=channels,
            metadata={
                "original_sr": sr if 'sr' in locals() else target_sr
            }
        )

    @staticmethod
    async def _load_audio_source(
        source: Union[str, bytes, Path, BinaryIO],
        librosa: Any,
        target_sr: int,
        mono: bool
    ) -> tuple[Any, Any, str | None]:
        # Load audio
        if isinstance(source, str) and source.startswith(("http://", "https://")):
            if aiohttp is None:
                raise ImportError(
                    "URL audio loading requires aiohttp; "
                    "install with: pip install -e .[distributed]"
                )
            async with aiohttp.ClientSession() as session:
                async with session.get(source) as resp:
                    data = await resp.read()
                    audio_data, sr = librosa.load(io.BytesIO(data), sr=target_sr, mono=mono)
            file_path = None
        elif isinstance(source, (str, Path)):
            file_path = str(source)
            audio_data, sr = librosa.load(file_path, sr=target_sr, mono=mono)
        elif isinstance(source, bytes):
            audio_data, sr = librosa.load(io.BytesIO(source), sr=target_sr, mono=mono)
            file_path = None
        else:
            raise ValueError(f"Unsupported audio source type: {type(source)}")
        return audio_data, sr, file_path

    @staticmethod
    def _preprocess_audio(
        audio_data: Any,
        sr: Any,
        librosa: Any,
        target_sr: int,
        mono: bool
    ) -> tuple[Any, float, int]:
        # Resample if needed
        if sr != target_sr:
            audio_data = librosa.resample(audio_data, orig_sr=sr, target_sr=target_sr)

        # Convert to mono if requested
        if mono and audio_data.ndim > 1:
            audio_data = audio_data.mean(axis=0)

        duration = len(audio_data) / target_sr
        channels = 1 if mono else (2 if audio_data.ndim > 1 else 1)
        return audio_data, duration, channels

    def _write_audio_cache(
        self,
        source: Union[str, bytes, Path, BinaryIO],
        audio_data: Any,
        target_sr: int
    ) -> tuple[str, Path, int]:
        # Save to cache
        file_id = hashlib.sha256(f"{time.time()}{str(source)}".encode()).hexdigest()[:16]
        cache_path = self.cache_dir / f"{file_id}.wav"

        import soundfile as sf
        sf.write(cache_path, audio_data, target_sr)

        file_size = cache_path.stat().st_size
        return file_id, cache_path, file_size

    async def load_video(
        self,
        source: Union[str, Path],
        max_frames: int = 100,
        target_fps: float = 1.0
    ) -> MediaFile:
        """Load and extract frames from video"""
        try:
            import cv2
        except ImportError:
            raise ImportError("opencv-python required for video processing: pip install opencv-python")

        source, file_id = await self._download_video_if_url(source)
        cap = cv2.VideoCapture(str(source))

        if not cap.isOpened():
            raise ValueError(f"Could not open video: {source}")

        fps, frame_count, width, height, duration = self._read_video_properties(cap, cv2)

        frames = self._extract_video_frames(cap, cv2, frame_count, fps, max_frames, target_fps)

        cap.release()

        file_id, frame_paths, file_size = self._save_video_frames(source, frames, cv2)

        return MediaFile(
            file_id=file_id,
            modality=ModalityType.VIDEO,
            format="mp4",
            file_path=str(source),
            file_size=file_size,
            mime_type="video/mp4",
            duration_video=duration,
            fps=fps,
            width=width,
            height=height,
            metadata={
                "frame_count": len(frames),
                "extracted_frames": len(frames),
                "frame_paths": frame_paths,
                "original_fps": fps
            }
        )

    @staticmethod
    def _read_video_properties(cap: Any, cv2: Any) -> tuple[float, int, int, int, float]:
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        duration = frame_count / fps if fps > 0 else 0
        return fps, frame_count, width, height, duration

    async def _download_video_if_url(
        self,
        source: Union[str, Path]
    ) -> tuple[Union[str, Path], str | None]:
        file_id: str | None = None
        if isinstance(source, str) and source.startswith(("http://", "https://")):
            if aiohttp is None or aiofiles is None:
                raise ImportError(
                    "URL video loading requires aiohttp/aiofiles; "
                    "install with: pip install -e .[distributed]"
                )
            # Download video
            async with aiohttp.ClientSession() as session:
                async with session.get(source) as resp:
                    data = await resp.read()

            file_id = hashlib.sha256(f"{time.time()}{str(source)}".encode()).hexdigest()[:16]
            temp_path = self.cache_dir / f"temp_{hashlib.sha256(source.encode()).hexdigest()[:16]}.mp4"
            async with aiofiles.open(temp_path, "wb") as f:
                await f.write(data)
            source = temp_path
        return source, file_id

    @staticmethod
    def _extract_video_frames(
        cap: Any,
        cv2: Any,
        frame_count: int,
        fps: float,
        max_frames: int,
        target_fps: float
    ) -> list[Any]:
        # Extract frames
        frames: list[Any] = []
        frame_interval = max(1, int(fps / target_fps)) if fps > 0 else 30

        for i in range(0, min(frame_count, max_frames * frame_interval), frame_interval):
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ret, frame = cap.read()
            if not ret:
                break

            # Convert BGR to RGB
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frames.append(frame_rgb)
        return frames

    def _save_video_frames(
        self,
        source: Union[str, Path],
        frames: list[Any],
        cv2: Any
    ) -> tuple[str, list[str], int]:
        # Save frames as individual images
        file_id = hashlib.sha256(f"{time.time()}{str(source)}".encode()).hexdigest()[:16]
        frames_dir = self.cache_dir / f"video_{file_id}_frames"
        frames_dir.mkdir(parents=True, exist_ok=True)

        frame_paths: list[str] = []
        for i, frame in enumerate(frames):
            frame_path = frames_dir / f"frame_{i:04d}.jpg"
            cv2.imwrite(str(frame_path), cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
            frame_paths.append(str(frame_path))

        file_size = sum(Path(p).stat().st_size for p in frame_paths)
        return file_id, frame_paths, file_size


class MultiModalInferenceEngine:
    """
    Multi-modal inference engine that can process text, images, audio, and video.
    """

    def __init__(
        self,
        model_id: str = "llava:7b",  # Default multi-modal model
        device: str = "auto",
        media_processor: MediaProcessor | None = None
    ):
        self.model_id = model_id
        self.device = device
        self.media_processor = media_processor or MediaProcessor()

        # Model would be loaded here
        # For now, we use a placeholder
        self.model = None
        self.tokenizer = None

        logger.info(f"Multi-modal engine initialized with model: {model_id}")

    async def infer(
        self,
        input_data: MultiModalInput,
        max_tokens: int = 512,
        temperature: float = 0.7,
        top_p: float = 0.9
    ) -> MultiModalResult:
        """
        Run multi-modal inference

        Args:
            input_data: Multi-modal input with text, images, audio, etc.
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            top_p: Top-p sampling

        Returns:
            MultiModalResult with generated text and any generated media
        """
        start_time = time.time()

        processed_images, processed_audio, processed_videos = await self._process_media_inputs(input_data)

        # Build prompt for model
        prompt = self._build_prompt(
            input_data.text,
            processed_images,
            processed_audio,
            processed_videos
        )

        # Run inference (placeholder - would use actual model)
        generated_text = await self._generate_text(
            prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            top_p=0.9
        )

        latency_ms = (time.time() - start_time) * 1000

        return self._build_infer_result(
            generated_text, latency_ms, processed_images, processed_audio, processed_videos
        )

    async def _process_media_inputs(
        self,
        input_data: MultiModalInput
    ) -> tuple[list[MediaFile], list[MediaFile], list[MediaFile]]:
        # Process all media inputs
        processed_images: list[MediaFile] = []
        processed_audio: list[MediaFile] = []
        processed_videos: list[MediaFile] = []

        # Process images
        for img in input_data.images:
            media_file = await self._process_image(img)
            if media_file:
                processed_images.append(media_file)

        # Process audio
        for aud in input_data.audio:
            media_file = await self._process_audio(aud)
            if media_file:
                processed_audio.append(media_file)

        # Process videos
        for vid in input_data.videos:
            media_file = await self._process_video(vid)
            if media_file:
                processed_videos.append(media_file)
        return processed_images, processed_audio, processed_videos

    @staticmethod
    def _build_infer_result(
        generated_text: str,
        latency_ms: float,
        processed_images: list[MediaFile],
        processed_audio: list[MediaFile],
        processed_videos: list[MediaFile]
    ) -> MultiModalResult:
        return MultiModalResult(
            text=generated_text,
            tokens=len(generated_text.split()),
            latency_ms=latency_ms,
            modality_outputs={
                ModalityType.TEXT: generated_text,
                ModalityType.IMAGE: [m.file_path for m in processed_images],
                ModalityType.AUDIO: [m.file_path for m in processed_audio],
                ModalityType.VIDEO: [m.file_path for m in processed_videos]
            },
            generated_media=processed_images + processed_audio + processed_videos,
            metadata={
                "images_processed": len(processed_images),
                "audio_processed": len(processed_audio),
                "videos_processed": len(processed_videos)
            }
        )

    async def _process_image(self, image: Union[str, bytes, Path, MediaFile]) -> MediaFile | None:
        """Process image input"""
        if isinstance(image, MediaFile):
            return image
        return await self.media_processor.load_image(image)

    async def _process_audio(self, audio: Union[str, bytes, Path, MediaFile]) -> MediaFile | None:
        """Process audio input"""
        if isinstance(audio, MediaFile):
            return audio
        return await self.media_processor.load_audio(audio)

    async def _process_video(self, video: Union[str, bytes, Path, MediaFile]) -> MediaFile | None:
        """Process video input"""
        if isinstance(video, MediaFile):
            return video
        if isinstance(video, bytes):
            temp_path = self.media_processor.cache_dir / f"video_{hashlib.sha256(video).hexdigest()[:16]}.mp4"
            temp_path.write_bytes(video)
            return await self.media_processor.load_video(temp_path)
        return await self.media_processor.load_video(video)

    def _build_prompt(
        self,
        text: str | None,
        images: list[MediaFile],
        audio: list[MediaFile],
        videos: list[MediaFile]
    ) -> str:
        """Build prompt for multi-modal model"""
        parts = []

        if text:
            parts.append(text)

        if images:
            parts.append(f"[Images: {len(images)} image(s)]")

        if audio:
            parts.append(f"[Audio: {len(audio)} audio file(s)]")

        if videos:
            parts.append(f"[Video: {len(videos)} video(s)]")

        return "\n".join(parts)

    async def _generate_text(
        self,
        prompt: str,
        max_tokens: int,
        temperature: float,
        top_p: float
    ) -> str:
        """Generate text using the model (placeholder)"""
        # In real implementation, this would call the actual model
        # For now, return a placeholder response
        return f"[Generated response for: {prompt[:100]}...]"


class MultiModalClient:
    """
    High-level client for multi-modal inference.
    """

    def __init__(
        self,
        model_id: str = "llava:7b",
        device: str = "auto",
        config: dict[str, Any] | None = None
    ):
        self.config = config or {}
        self.engine = MultiModalInferenceEngine(model_id, device)
        self.session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> "MultiModalClient":
        if aiohttp is None:
            raise ImportError(
                "MultiModalClient requires aiohttp; "
                "install with: pip install -e .[distributed]"
            )
        self.session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self.session:
            await self.session.close()

    async def infer(
        self,
        text: str | None = None,
        images: list[str | bytes | Path | MediaFile] | None = None,
        audio: list[str | bytes | Path | MediaFile] | None = None,
        videos: list[str | bytes | Path | MediaFile] | None = None,
        **kwargs: Any
    ) -> MultiModalResult:
        """Run multi-modal inference"""
        input_data = MultiModalInput(
            text=text,
            images=images or [],
            audio=audio or [],
            videos=videos or []
        )

        return await self.engine.infer(input_data, **kwargs)

    async def chat_with_image(
        self,
        image: Union[str, bytes, Path],
        prompt: str,
        **kwargs: Any
    ) -> MultiModalResult:
        """Chat with an image"""
        return await self.infer(text=prompt, images=[image], **kwargs)

    async def chat_with_audio(
        self,
        audio: Union[str, bytes, Path],
        prompt: str,
        **kwargs: Any
    ) -> MultiModalResult:
        """Chat with audio"""
        return await self.infer(text=prompt, audio=[audio], **kwargs)

    async def analyze_video(
        self,
        video: Union[str, Path],
        prompt: str = "Describe this video",
        **kwargs: Any
    ) -> MultiModalResult:
        """Analyze a video"""
        return await self.infer(text=prompt, videos=[video], **kwargs)


# Utility functions
async def quick_multimodal_infer(
    prompt: str,
    images: list[str | bytes | Path | MediaFile] | None = None,
    audio: list[str | bytes | Path | MediaFile] | None = None,
    videos: list[str | bytes | Path | MediaFile] | None = None,
    model: str = "llava:7b",
    **kwargs: Any
) -> MultiModalResult:
    """Quick one-off multi-modal inference"""
    async with MultiModalClient(model) as client:
        return await client.infer(
            text=prompt,
            images=images or [],
            audio=audio or [],
            videos=videos or [],
            **kwargs
        )


def infer_multimodal_sync(
    prompt: str,
    images: list[str | bytes | Path | MediaFile] | None = None,
    audio: list[str | bytes | Path | MediaFile] | None = None,
    videos: list[str | bytes | Path | MediaFile] | None = None,
    model: str = "llava:7b",
    **kwargs: Any
) -> MultiModalResult:
    """Synchronous multi-modal inference"""
    return asyncio.run(quick_multimodal_infer(prompt, images, audio, videos, model, **kwargs))


async def stream_infer_multimodal(
    prompt: str,
    images: list[str | bytes | Path | MediaFile] | None = None,
    audio: list[str | bytes | Path | MediaFile] | None = None,
    videos: list[str | bytes | Path | MediaFile] | None = None,
    model: str = "llava:7b",
    **kwargs: Any
) -> AsyncGenerator[MultiModalResult, None]:
    """Streaming variant: yields the completed result once it is ready.

    The underlying engine is not token-streaming today, so this is a
    one-item async generator — callers can ``async for`` uniformly and
    get a real stream later without API change.
    """
    result = await quick_multimodal_infer(prompt, images, audio, videos, model, **kwargs)
    yield result


# Image utilities
async def download_image(url: str, save_path: str | None = None) -> str:
    """Download image from URL"""
    if aiohttp is None:
        raise ImportError(
            "download_image requires aiohttp; install with: pip install -e .[distributed]"
        )
    async with aiohttp.ClientSession() as session:
        async with session.get(url) as resp:
            data = await resp.read()

    if save_path:
        if aiofiles is None:
            raise ImportError(
                "Saving downloaded images requires aiofiles; "
                "install with: pip install -e .[distributed]"
            )
        async with aiofiles.open(save_path, "wb") as f:
            await f.write(data)
        return save_path

    # Return base64 encoded
    return base64.b64encode(data).decode()


def encode_image_base64(image_path: str) -> str:
    """Encode image file to base64"""
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode()


def decode_image_base64(base64_str: str, save_path: str | None = None) -> bytes | str:
    """Decode base64 image"""
    data = base64.b64decode(base64_str)
    if save_path:
        with open(save_path, "wb") as f:
            f.write(data)
        return save_path
    return data


async def transcribe_audio(audio_path: str, model: str = "whisper") -> str:
    """Transcribe audio to text (placeholder)"""
    # Would integrate with Whisper or similar
    return f"[Transcription of {audio_path}]"


async def generate_speech(text: str, voice: str = "default", output_path: str | None = None) -> str:
    """Generate speech from text (placeholder)"""
    # Would integrate with TTS
    if output_path:
        Path(output_path).write_bytes(b"dummy_audio_data")
        return output_path
    return base64.b64encode(b"dummy_audio_data").decode()


async def generate_image(
    prompt: str,
    model: str = "stable-diffusion",
    width: int = 512,
    height: int = 512,
    output_path: str | None = None
) -> str:
    """Generate image from text (placeholder)"""
    # Would integrate with Stable Diffusion or similar
    if output_path:
        Path(output_path).write_bytes(b"dummy_image_data")
        return output_path
    return base64.b64encode(b"dummy_image_data").decode()


# Export
__all__ = [
    "ModalityType",
    "ImageFormat",
    "AudioFormat",
    "VideoFormat",
    "MediaFile",
    "MultiModalInput",
    "MultiModalResult",
    "MediaProcessor",
    "MultiModalInferenceEngine",
    "MultiModalClient",
    "quick_multimodal_infer",
    "infer_multimodal_sync",
    "stream_infer_multimodal",
    "download_image",
    "encode_image_base64",
    "decode_image_base64",
    "transcribe_audio",
    "generate_speech",
    "generate_image",
]
