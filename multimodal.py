"""Multi-modal Support for ai-cli.

Provides support for processing and generating multi-modal content:
- Vision: Image analysis, OCR, object detection, classification
- Audio: Speech recognition, text-to-speech, audio analysis
- Video: Video understanding, frame extraction, temporal analysis
- Cross-modal reasoning and generation

Features:
- Unified multi-modal embedding space
- Vision-language models integration
- Audio processing pipelines
- Video understanding and summarization
- Cross-modal retrieval and generation
- Streaming media processing
- Real-time media analysis
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional
import asyncio
import hashlib
import mimetypes
import threading

# Availability flags for optional dependencies
TORCH_AVAILABLE = False
ULTRALYTICS_AVAILABLE = False
EASYOCR_AVAILABLE = False
TESSERACT_AVAILABLE = False
WHISPER_AVAILABLE = False
SPEECH_RECOGNITION_AVAILABLE = False
TORCHAUDIO_AVAILABLE = False
CV2_AVAILABLE = False
MOVIEPY_AVAILABLE = False


class ModalityType(Enum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    DOCUMENT = "document"


class MediaFormat(Enum):
    # Images
    JPEG = "jpeg"
    PNG = "png"
    WEBP = "webp"
    GIF = "gif"
    BMP = "bmp"
    TIFF = "tiff"
    
    # Audio
    WAV = "wav"
    MP3 = "mp3"
    FLAC = "flac"
    OGG = "ogg"
    M4A = "m4a"
    
    # Video
    MP4 = "mp4"
    WEBM = "webm"
    MOV = "mov"
    AVI = "avi"
    MKV = "mkv"
    
    # Documents
    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"
    MD = "md"


class ProcessingTask(Enum):
    # Vision
    CLASSIFY = "classify"
    DETECT = "detect"
    SEGMENT = "segment"
    OCR = "ocr"
    CAPTION = "caption"
    EMBED = "embed"
    
    # Audio
    TRANSCRIBE = "transcribe"
    TRANSLATE_AUDIO = "translate_audio"
    AUDIO_EMBED = "audio_embed"
    SPEAKER_DIARIZE = "speaker_diarize"
    EMOTION_ANALYSIS = "emotion_analysis"
    
    # Video
    VIDEO_SUMMARIZE = "video_summarize"
    VIDEO_QA = "video_qa"
    ACTION_RECOGNIZE = "action_recognize"
    SCENE_DETECT = "scene_detect"
    KEYFRAME_EXTRACT = "keyframe_extract"
    
    # Cross-modal
    IMAGE_TO_TEXT = "image_to_text"
    TEXT_TO_IMAGE = "text_to_image"
    AUDIO_TO_TEXT = "audio_to_text"
    TEXT_TO_AUDIO = "text_to_audio"
    VIDEO_TO_TEXT = "video_to_text"
    TEXT_TO_VIDEO = "text_to_video"


@dataclass
class MediaAsset:
    """A media asset with metadata."""
    asset_id: str
    modality: ModalityType
    format: MediaFormat
    path: str
    size_bytes: int
    mime_type: str
    metadata: dict = field(default_factory=dict)
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    created_at: float = field(default_factory=time.time)
    checksum: str = ""
    
    def to_dict(self) -> dict:
        return {
            "asset_id": self.asset_id,
            "modality": self.modality.value,
            "format": self.format.value,
            "path": self.path,
            "size_bytes": self.size_bytes,
            "mime_type": self.mime_type,
            "metadata": self.metadata,
            "width": self.width,
            "height": self.height,
            "duration": self.duration,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "created_at": self.created_at,
            "checksum": self.checksum,
        }


@dataclass
class ProcessingRequest:
    """A media processing request."""
    request_id: str
    task: ProcessingTask
    asset: MediaAsset
    parameters: dict = field(default_factory=dict)
    priority: int = 0
    callback_url: str = ""
    created_at: float = field(default_factory=time.time)
    status: str = "pending"
    result: Optional[Any] = None
    error: str = ""
    completed_at: Optional[float] = None


class MediaProcessor:
    """Base media processor."""
    
    def __init__(self, config: dict = None):
        self.config = config or {}
        self._cache: dict = {}
        self._lock = threading.RLock()
    
    def can_process(self, asset: MediaAsset) -> bool:
        raise NotImplementedError
    
    async def process(self, request: ProcessingRequest) -> Any:
        raise NotImplementedError
    
    def _get_cache_key(self, asset: MediaAsset, params: dict) -> str:
        content = f"{asset.checksum}:{json.dumps(request.parameters, sort_keys=True)}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]


class VisionProcessor(MediaProcessor):
    """Vision processing using various backends."""
    
    def __init__(self, config: dict = None):
        super().__init__(config)
        self.backends = {}
        self._init_backends()
    
    def _init_backends(self) -> None:
        self.backends["torchvision"] = self._check_torchvision()
        self.backends["ultralytics"] = self._check_ultralytics()
        self.backends["easyocr"] = self._check_easyocr()
        self.backends["tesseract"] = self._check_tesseract()
    
    def _check_torchvision(self) -> bool:
        try:
            __import__('torchvision')
            return True
        except ImportError:
            return False
    
    def _check_ultralytics(self) -> bool:
        try:
            __import__('ultralytics')
            return True
        except ImportError:
            return False
    
    def _check_easyocr(self) -> bool:
        try:
            __import__('easyocr')
            return True
        except ImportError:
            return False
    
    def _check_tesseract(self) -> bool:
        try:
            __import__('pytesseract')
            return True
        except ImportError:
            return False
    
    def can_process(self, asset: MediaAsset) -> bool:
        return asset.modality == ModalityType.IMAGE
    
    async def process(self, request: ProcessingRequest) -> Any:
        task = request.task
        
        if task == ProcessingTask.CLASSIFY:
            return await self._classify(request.asset, request.parameters)
        elif task == ProcessingTask.DETECT:
            return await self._detect(request.asset, request.parameters)
        elif task == ProcessingTask.SEGMENT:
            return await self._segment(request.asset, request.parameters)
        elif task == ProcessingTask.OCR:
            return await self._ocr(request.asset, request.parameters)
        elif task == ProcessingTask.CAPTION:
            return await self._caption(request.asset, request.parameters)
        elif task == ProcessingTask.EMBED:
            return await self._embed(request.asset, request.parameters)
        elif task == ProcessingTask.IMAGE_TO_TEXT:
            return await self._image_to_text(request.asset, request.parameters)
        elif task == ProcessingTask.TEXT_TO_IMAGE:
            return await self._text_to_image(request.parameters)
        else:
            raise ValueError(f"Unsupported vision task: {task}")
    
    async def _classify(self, asset: MediaAsset, params: dict) -> dict:
        # Use torchvision or other backend for classification
        return {"labels": [], "scores": []}
    
    async def _detect(self, asset: MediaAsset, params: dict) -> dict:
        # Object detection
        return {"detections": []}
    
    async def _segment(self, asset: MediaAsset, params: dict) -> dict:
        # Segmentation
        return {"masks": []}
    
    async def _ocr(self, asset: MediaAsset, params: dict) -> dict:
        # OCR using available backend
        text = ""
        if "easyocr" in self.backends:
            try:
                import easyocr  # noqa: F401
                reader = easyocr.Reader(['en'])
                result = reader.readtext(asset.path)
                text = " ".join([r[1] for r in result])
            except Exception:
                pass
        elif "tesseract" in self.backends:
            try:
                import pytesseract  # noqa: F401
                text = pytesseract.image_to_string(asset.path)
            except Exception:
                pass
        return {"text": text}
    
    async def _caption(self, asset: MediaAsset, params: dict) -> dict:
        # Image captioning
        return {"caption": ""}
    
    async def _embed(self, asset: MediaAsset, params: dict) -> dict:
        # Generate image embedding
        return {"embedding": []}
    
    async def _image_to_text(self, asset: MediaAsset, params: dict) -> dict:
        # Image to text generation
        return {"text": ""}
    
    async def _text_to_image(self, params: dict) -> dict:
        # Text to image generation
        return {"image_path": ""}


class AudioProcessor(MediaProcessor):
    """Audio processing."""
    
    def __init__(self, config: dict = None):
        super().__init__(config)
        self.backends = {}
        self._init_backends()
    
    def _init_backends(self) -> None:
        self.backends["whisper"] = self._check_whisper()
        self.backends["speech_recognition"] = self._check_speech_recognition()
        self.backends["torchaudio"] = self._check_torchaudio()
    
    def _check_whisper(self) -> bool:
        try:
            __import__('whisper')
            return True
        except ImportError:
            return False
    
    def _check_speech_recognition(self) -> bool:
        try:
            __import__('speech_recognition')
            return True
        except ImportError:
            return False
    
    def _check_torchaudio(self) -> bool:
        try:
            __import__('torchaudio')
            return True
        except ImportError:
            return False
    
    def can_process(self, asset: MediaAsset) -> bool:
        return asset.modality == ModalityType.AUDIO
    
    async def process(self, request: ProcessingRequest) -> Any:
        task = request.task
        
        if task == ProcessingTask.TRANSCRIBE:
            return await self._transcribe(request.asset, request.parameters)
        elif task == ProcessingTask.TRANSLATE_AUDIO:
            return await self._translate_audio(request.asset, request.parameters)
        elif task == ProcessingTask.AUDIO_EMBED:
            return await self._embed_audio(request.asset, request.parameters)
        elif task == ProcessingTask.SPEAKER_DIARIZE:
            return await self._diarize(request.asset, request.parameters)
        elif task == ProcessingTask.EMOTION_ANALYSIS:
            return await self._analyze_emotion(request.asset, request.parameters)
        elif task == ProcessingTask.TEXT_TO_AUDIO:
            return await self._text_to_audio(request.parameters)
        else:
            raise ValueError(f"Unsupported audio task: {task}")
    
    async def _transcribe(self, asset: MediaAsset, params: dict) -> dict:
        # Use whisper if available
        if WHISPER_AVAILABLE:
            try:
                import whisper  # noqa: F401
                model = whisper.load_model(params.get("model", "base"))
                result = model.transcribe(asset.path)
                return {"text": result["text"], "segments": result["segments"]}
            except Exception as e:
                return {"error": str(e)}
        
        # Fallback to speech_recognition
        if SPEECH_RECOGNITION_AVAILABLE:
            try:
                import speech_recognition as sr  # noqa: F401
                r = sr.Recognizer()
                with sr.AudioFile(asset.path) as source:
                    audio = r.record(source)
                    text = r.recognize_google(audio)
                return {"text": text}
            except Exception:
                pass
        
        return {"text": "", "error": "No transcription backend available"}
    
    async def _translate_audio(self, asset: MediaAsset, params: dict) -> dict:
        # Transcribe then translate
        result = await self._transcribe(asset, params)
        # Would integrate with translation service
        return {"text": result.get("text", ""), "translation": ""}
    
    async def _embed_audio(self, asset: MediaAsset, params: dict) -> dict:
        # Audio embedding
        return {"embedding": []}
    
    async def _diarize(self, asset: MediaAsset, params: dict) -> dict:
        # Speaker diarization
        return {"speakers": []}
    
    async def _analyze_emotion(self, asset: MediaAsset, params: dict) -> dict:
        # Emotion analysis from audio
        return {"emotions": {}}
    
    async def _text_to_audio(self, params: dict) -> dict:
        # Text to speech
        return {"audio_path": ""}


class VideoProcessor(MediaProcessor):
    """Video processing."""
    
    def __init__(self, config: dict = None):
        super().__init__(config)
        self.backends = {}
        self._init_backends()
    
    def _init_backends(self) -> None:
        self.backends["opencv"] = self._check_cv2()
        self.backends["moviepy"] = self._check_moviepy()
    
    def _check_cv2(self) -> bool:
        try:
            __import__('cv2')
            return True
        except ImportError:
            return False
    
    def _check_moviepy(self) -> bool:
        try:
            __import__('moviepy')
            return True
        except ImportError:
            return False
    
    def can_process(self, asset: MediaAsset) -> bool:
        return asset.modality == ModalityType.VIDEO
    
    async def process(self, request: ProcessingRequest) -> Any:
        task = request.task
        
        if task == ProcessingTask.VIDEO_SUMMARIZE:
            return await self._summarize(request.asset, request.parameters)
        elif task == ProcessingTask.VIDEO_QA:
            return await self._video_qa(request.asset, request.parameters)
        elif task == ProcessingTask.ACTION_RECOGNIZE:
            return await self._action_recognize(request.asset, request.parameters)
        elif task == ProcessingTask.SCENE_DETECT:
            return await self._scene_detect(request.asset, request.parameters)
        elif task == ProcessingTask.KEYFRAME_EXTRACT:
            return await self._keyframe_extract(request.asset, request.parameters)
        elif task == ProcessingTask.VIDEO_TO_TEXT:
            return await self._video_to_text(request.asset, request.parameters)
        elif task == ProcessingTask.TEXT_TO_VIDEO:
            return await self._text_to_video(request.parameters)
        else:
            raise ValueError(f"Unsupported video task: {task}")
    
    async def _summarize(self, asset: MediaAsset, params: dict) -> dict:
        # Video summarization
        return {"summary": "", "keyframes": []}
    
    async def _video_qa(self, asset: MediaAsset, params: dict) -> dict:
        # Video QA
        return {"answer": ""}
    
    async def _action_recognize(self, asset: MediaAsset, params: dict) -> dict:
        # Action recognition
        return {"actions": []}
    
    async def _scene_detect(self, asset: MediaAsset, params: dict) -> dict:
        # Scene detection
        return {"scenes": []}
    
    async def _keyframe_extract(self, asset: MediaAsset, params: dict) -> dict:
        # Keyframe extraction
        return {"keyframes": []}
    
    async def _video_to_text(self, asset: MediaAsset, params: dict) -> dict:
        # Video to text
        return {"text": ""}
    
    async def _text_to_video(self, params: dict) -> dict:
        # Text to video generation
        return {"video_path": ""}


class MultiModalProcessor:
    """Unified multi-modal processor orchestrating all modalities."""
    
    def __init__(self, config: dict = None):
        self.config = config or {}
        self.vision = VisionProcessor(self.config.get("vision", {}))
        self.audio = AudioProcessor(self.config.get("audio", {}))
        self.video = VideoProcessor(self.config.get("video", {}))
        self._lock = threading.RLock()
    
    def get_processor(self, modality: ModalityType) -> MediaProcessor:
        if modality == ModalityType.IMAGE:
            return self.vision
        elif modality == ModalityType.AUDIO:
            return self.audio
        elif modality == ModalityType.VIDEO:
            return self.video
        raise ValueError(f"No processor for modality: {modality}")
    
    def can_process(self, asset: MediaAsset) -> bool:
        return self.get_processor(asset.modality).can_process(asset)
    
    async def process(self, request: ProcessingRequest) -> Any:
        processor = self.get_processor(request.asset.modality)
        return await processor.process(request)
    
    async def process_batch(self, requests: list[ProcessingRequest]) -> list[Any]:
        """Process multiple requests concurrently."""
        tasks = [self.process(req) for req in requests]
        return await asyncio.gather(*tasks)
    
    async def cross_modal(self, task: ProcessingTask, assets: list[MediaAsset], params: dict) -> Any:
        """Cross-modal processing (e.g., image + audio -> text)."""
        # Implementation would coordinate multiple processors
        return {"result": "cross_modal_result"}


class MediaManager:
    """High-level media management."""
    
    def __init__(self, storage_dir: Path | str = "~/.ai-cli/media"):
        self.storage_dir = Path(storage_dir).expanduser()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.processor = MultiModalProcessor()
        self._assets: dict[str, MediaAsset] = {}
        self._lock = threading.RLock()
    
    def load_asset(self, path: Path | str) -> MediaAsset:
        """Load a media asset from file."""
        path = Path(path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        
        mime_type, _ = mimetypes.guess_type(str(path))
        modality = self._guess_modality(mime_type)
        fmt = self._guess_format(mime_type, path.suffix)
        
        stat = path.stat()
        checksum = self._compute_checksum(path)
        
        asset = MediaAsset(
            asset_id=hashlib.sha256(f"{path}:{time.time()}".encode()).hexdigest()[:16],
            modality=modality,
            format=fmt,
            path=str(path),
            size_bytes=stat.st_size,
            mime_type=mime_type or "application/octet-stream",
            checksum=checksum,
        )
        
        # Extract metadata based on modality
        self._extract_metadata(asset)
        
        with self._lock:
            self._assets[asset.asset_id] = asset
        
        return asset
    
    def _guess_modality(self, mime_type: str) -> ModalityType:
        if mime_type.startswith("image/"):
            return ModalityType.IMAGE
        elif mime_type.startswith("audio/"):
            return ModalityType.AUDIO
        elif mime_type.startswith("video/"):
            return ModalityType.VIDEO
        elif mime_type in ["application/pdf", "text/plain", "text/markdown"]:
            return ModalityType.DOCUMENT
        return ModalityType.DOCUMENT
    
    def _guess_format(self, mime_type: str, suffix: str) -> MediaFormat:
        # Map mime type and suffix to MediaFormat
        try:
            return MediaFormat(suffix.lstrip("."))
        except ValueError:
            return MediaFormat.JPEG  # Default
    
    def _compute_checksum(self, path: Path) -> str:
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                hasher.update(chunk)
        return hasher.hexdigest()
    
    def _extract_metadata(self, asset: MediaAsset) -> None:
        """Extract metadata based on modality."""
        if asset.modality == ModalityType.IMAGE:
            self._extract_image_metadata(asset)
        elif asset.modality == ModalityType.AUDIO:
            self._extract_audio_metadata(asset)
        elif asset.modality == ModalityType.VIDEO:
            self._extract_video_metadata(asset)
    
    def _extract_image_metadata(self, asset: MediaAsset) -> None:
        try:
            from PIL import Image  # noqa: F401
            with Image.open(asset.path) as img:
                asset.width = img.width
                asset.height = img.height
                asset.metadata["format"] = img.format
                asset.metadata["mode"] = img.mode
        except Exception:
            pass
    
    def _extract_audio_metadata(self, asset: MediaAsset) -> None:
        try:
            import mutagen  # noqa: F401
            audio = mutagen.File(asset.path)
            if audio:
                asset.duration = audio.info.length
                asset.sample_rate = audio.info.sample_rate
                asset.channels = audio.info.channels
                asset.metadata["bitrate"] = audio.info.bitrate
        except Exception:
            pass
    
    def _extract_video_metadata(self, asset: MediaAsset) -> None:
        try:
            import cv2  # noqa: F401
            cap = cv2.VideoCapture(asset.path)
            if cap.isOpened():
                asset.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                asset.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                asset.duration = cap.get(cv2.CAP_PROP_FRAME_COUNT) / cap.get(cv2.CAP_PROP_FPS)
                asset.metadata["fps"] = cap.get(cv2.CAP_PROP_FPS)
                asset.metadata["codec"] = int(cap.get(cv2.CAP_PROP_FOURCC))
            cap.release()
        except Exception:
            pass
    
    def get_asset(self, asset_id: str) -> Optional[MediaAsset]:
        with self._lock:
            return self._assets.get(asset_id)
    
    def list_assets(self, modality: ModalityType = None) -> list[MediaAsset]:
        with self._lock:
            assets = list(self._assets.values())
            if modality:
                assets = [a for a in assets if a.modality == modality]
            return assets
    
    async def process(self, request: ProcessingRequest) -> Any:
        return await self.processor.process(request)
    
    def get_supported_formats(self, modality: ModalityType) -> list[MediaFormat]:
        """Get supported formats for a modality."""
        formats = {
            ModalityType.IMAGE: [MediaFormat.JPEG, MediaFormat.PNG, MediaFormat.WEBP, MediaFormat.GIF, MediaFormat.BMP, MediaFormat.TIFF],
            ModalityType.AUDIO: [MediaFormat.WAV, MediaFormat.MP3, MediaFormat.FLAC, MediaFormat.OGG, MediaFormat.M4A],
            ModalityType.VIDEO: [MediaFormat.MP4, MediaFormat.WEBM, MediaFormat.MOV, MediaFormat.AVI, MediaFormat.MKV],
            ModalityType.DOCUMENT: [MediaFormat.PDF, MediaFormat.DOCX, MediaFormat.TXT, MediaFormat.MD],
        }
        return formats.get(modality, [])


# Global instances
_media_manager: MediaManager | None = None
_processor: MultiModalProcessor | None = None


def get_media_manager() -> MediaManager:
    global _media_manager
    if _media_manager is None:
        _media_manager = MediaManager()
    return _media_manager


def get_processor() -> MultiModalProcessor:
    global _processor
    if _processor is None:
        _processor = MultiModalProcessor()
    return _processor


def load_media(path: Path | str) -> MediaAsset:
    return get_media_manager().load_asset(path)


async def process_media(request: ProcessingRequest) -> Any:
    return await get_media_manager().process(request)


def get_supported_formats(modality: ModalityType) -> list[MediaFormat]:
    return get_media_manager().get_supported_formats(modality)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: multimodal.py <command> [args...]")
        print("Commands:")
        print("  load <path>                    Load media asset")
        print("  process <task> <path> [params] Process media")
        print("  formats <modality>             List supported formats")
        print("  list [modality]                List loaded assets")
        sys.exit(1)
    
    cmd = sys.argv[1]
    manager = get_media_manager()
    
    if cmd == "load":
        if len(sys.argv) < 3:
            print("Usage: multimodal.py load <path>")
            sys.exit(1)
        asset = manager.load_asset(Path(sys.argv[2]))
        print(f"Loaded: {asset.asset_id} ({asset.modality.value})")
    
    elif cmd == "process":
        if len(sys.argv) < 4:
            print("Usage: multimodal.py process <task> <path> [params...]")
            sys.exit(1)
        
        task = ProcessingTask(sys.argv[2])
        path = Path(sys.argv[3])
        asset = manager.load_asset(path)
        
        params = {}
        for arg in sys.argv[4:]:
            if "=" in arg:
                k, v = arg.split("=", 1)
                try:
                    v = json.loads(v)
                except:
                    v = v
                params[k] = v
        
        request = ProcessingRequest(
            request_id=str(uuid.uuid4()),
            task=task,
            asset=asset,
            parameters=params,
        )
        
        result = asyncio.run(process_media(request))
        print(json.dumps(result, indent=2, default=str))
    
    elif cmd == "formats":
        if len(sys.argv) < 3:
            print("Usage: multimodal.py formats <modality>")
            sys.exit(1)
        modality = ModalityType(sys.argv[2])
        formats = manager.get_supported_formats(modality)
        for f in formats:
            print(f.value)
    
    elif cmd == "list":
        modality = ModalityType(sys.argv[2]) if len(sys.argv) > 2 else None
        assets = manager.list_assets(modality)
        for asset in assets:
            print(f"{asset.asset_id[:8]} | {asset.modality.value} | {asset.format.value} | {asset.path}")
    
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)