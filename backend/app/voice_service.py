"""Local speech-to-text voice assistant powered by Faster-Whisper (no external audio uploads)."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from typing import Any

VOICE_MODEL_SIZES: dict[str, str] = {
    "tiny": "~75 MB",
    "base": "~145 MB",
    "small": "~480 MB",
    "medium": "~1.5 GB",
}


def detect_compute_device() -> tuple[str, str]:
    """Detect CUDA GPU availability with automatic CPU int8 fallback."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


class VoiceService:
    """Explicitly managed local Faster-Whisper transcription service."""

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._lock = threading.Lock()
        self._model_size = "small"
        self._model: Any = None
        self._downloading = False
        self._download_progress = 0
        self._download_error: str | None = None

    def _is_model_cached(self, model_size: str) -> bool:
        if not self._models_dir.exists():
            return False
        for p in self._models_dir.iterdir():
            if model_size in p.name.lower():
                return True
        return False

    def get_status(self) -> dict[str, Any]:
        device, compute_type = detect_compute_device()
        with self._lock:
            return {
                "engine": "faster-whisper",
                "model_size": self._model_size,
                "estimated_size": VOICE_MODEL_SIZES.get(self._model_size, "unknown"),
                "available_sizes": VOICE_MODEL_SIZES,
                "model_loaded": self._model is not None,
                "model_cached": self._is_model_cached(self._model_size),
                "downloading": self._downloading,
                "download_progress": self._download_progress,
                "download_error": self._download_error,
                "device": device,
                "compute_type": compute_type,
                "supported_languages": ["en", "ta", "auto (Tamil + English)"],
                "external_uploads": False,
            }

    def download_and_load_model(self, model_size: str = "small") -> dict[str, Any]:
        """Explicitly download (if needed) and load the Faster-Whisper model locally."""
        if model_size not in VOICE_MODEL_SIZES:
            raise ValueError(f"Unsupported Whisper model size: '{model_size}'")

        device, compute_type = detect_compute_device()
        with self._lock:
            self._model_size = model_size
            self._downloading = True
            self._download_progress = 10
            self._download_error = None

        try:
            from faster_whisper import WhisperModel

            self._models_dir.mkdir(parents=True, exist_ok=True)
            model = WhisperModel(
                model_size,
                device=device,
                compute_type=compute_type,
                download_root=str(self._models_dir),
            )
            with self._lock:
                self._model = model
                self._downloading = False
                self._download_progress = 100
        except Exception as exc:
            with self._lock:
                self._downloading = False
                self._download_progress = 0
                self._download_error = str(exc)[:240]
            raise
        return self.get_status()

    def transcribe_audio_bytes(
        self,
        audio_bytes: bytes,
        *,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Transcribe recorded audio bytes locally; never sends microphone audio externally."""
        if not audio_bytes:
            raise ValueError("Audio recording is empty.")

        with self._lock:
            model = self._model

        if model is None:
            raise RuntimeError(
                f"Local Faster-Whisper model '{self._model_size}' is not loaded. "
                "Download/load the voice model in Settings or Voice Assistant first."
            )

        lang_arg = None if not language or language == "auto" else language
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tf.write(audio_bytes)
                tmp_path = tf.name

            segments, info = model.transcribe(
                tmp_path,
                language=lang_arg,
                vad_filter=True,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
            return {
                "text": text,
                "language": getattr(info, "language", lang_arg or "unknown"),
                "language_probability": round(float(getattr(info, "language_probability", 0.0)), 3),
                "duration_sec": round(float(getattr(info, "duration", 0.0)), 2),
            }
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
