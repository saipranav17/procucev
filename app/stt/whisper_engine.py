"""Self-hosted faster-whisper STT engine with VAD and automatic language detection."""

from __future__ import annotations

import asyncio
import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from app.core.config import Settings
from app.services.audio import TARGET_SAMPLE_RATE
from app.services.transliteration import apply_script_mode, infer_languages
from app.stt.base import BaseSTTEngine, ScriptMode, TranscriptResult, TranscriptSegment

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)


class WhisperSTTEngine(BaseSTTEngine):
    """Speech-to-text backend powered by faster-whisper on CPU/GPU."""

    def __init__(self, settings: Settings) -> None:
        self._model_size = settings.whisper_model or "small"
        self._device = settings.whisper_device
        self._compute_type = settings.whisper_compute_type
        self._cache_dir = Path(settings.whisper_model_cache)
        self._vad_filter = settings.whisper_vad_filter
        self._model: WhisperModel | None = None
        self._load_lock = threading.Lock()
        self._infer_lock = asyncio.Lock()

    @property
    def name(self) -> str:
        """Return engine identifier including configured Whisper model size."""
        return f"whisper:{self._model_size}"

    def _instantiate_model(self, *, local_files_only: bool) -> "WhisperModel":
        """Construct a faster-whisper model, optionally restricted to the local cache."""
        from faster_whisper import WhisperModel

        try:
            return WhisperModel(
                self._model_size,
                device=self._device,
                compute_type=self._compute_type,
                download_root=str(self._cache_dir),
                local_files_only=local_files_only,
            )
        except TypeError:
            # Older faster-whisper versions without the local_files_only argument.
            return WhisperModel(
                self._model_size,
                device=self._device,
                compute_type=self._compute_type,
                download_root=str(self._cache_dir),
            )

    def _get_or_load_model(self) -> WhisperModel:
        """Load and cache the faster-whisper model in a thread-safe manner.

        Prefer an on-disk copy (for example one baked into the image at build
        time) so startup never blocks on a slow or blocked Hugging Face download.
        Fall back to downloading only when the model is not already cached.
        """
        if self._model is not None:
            return self._model

        with self._load_lock:
            if self._model is None:
                self._cache_dir.mkdir(parents=True, exist_ok=True)
                logger.info(
                    "Loading faster-whisper model=%s device=%s compute_type=%s cache=%s",
                    self._model_size,
                    self._device,
                    self._compute_type,
                    self._cache_dir,
                )
                try:
                    self._model = self._instantiate_model(local_files_only=True)
                    logger.info(
                        "Loaded faster-whisper model=%s from local cache.",
                        self._model_size,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Model %s not found in local cache (%s); downloading...",
                        self._model_size,
                        exc,
                    )
                    self._model = self._instantiate_model(local_files_only=False)
                    logger.info(
                        "Loaded faster-whisper model=%s successfully.",
                        self._model_size,
                    )
        return self._model

    async def warmup(self) -> None:
        """Preload Whisper weights in a background worker thread."""
        await asyncio.to_thread(self._get_or_load_model)

    def _transcribe_sync(
        self,
        audio_pcm_16k: np.ndarray,
        script_mode: ScriptMode,
    ) -> TranscriptResult:
        """Run synchronous CTranslate2 inference on 16 kHz mono float32 PCM."""
        duration = float(audio_pcm_16k.size) / float(TARGET_SAMPLE_RATE)
        if audio_pcm_16k.size < int(TARGET_SAMPLE_RATE * 0.25):
            return TranscriptResult(
                text="",
                language="unknown",
                detected_languages=[],
                segments=[],
                duration_seconds=duration,
                engine=self.name,
            )

        model = self._get_or_load_model()
        initial_prompt = (
            "Namaste, today we are discussing Hindi aur English code-mixed speech."
            if script_mode == "hinglish"
            else "नमस्ते, today we are discussing हिंदी and English code-mixed speech."
        )

        segments_iter, info = model.transcribe(
            audio_pcm_16k,
            language=None,  # Auto-detect language; never hard-coded
            task="transcribe",
            beam_size=5,
            vad_filter=self._vad_filter,
            vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 200},
            condition_on_previous_text=True,
            initial_prompt=initial_prompt,
        )

        primary_lang = (getattr(info, "language", None) or "unknown").lower()
        collected_segments: list[TranscriptSegment] = []
        raw_texts: list[str] = []

        for seg in segments_iter:
            raw_seg_text = (seg.text or "").strip()
            if not raw_seg_text:
                continue
            raw_texts.append(raw_seg_text)
            formatted_seg = apply_script_mode(raw_seg_text, script_mode=script_mode)
            if not formatted_seg:
                continue
            seg_langs = infer_languages(raw_seg_text, primary_language=primary_lang)
            collected_segments.append(
                TranscriptSegment(
                    start=round(float(seg.start), 3),
                    end=round(float(seg.end), 3),
                    text=formatted_seg,
                    language=seg_langs[0] if seg_langs else primary_lang,
                )
            )

        raw_full = " ".join(raw_texts).strip()
        formatted_full = apply_script_mode(raw_full, script_mode=script_mode)
        detected_languages = infer_languages(raw_full, primary_language=primary_lang) if raw_full else []

        return TranscriptResult(
            text=formatted_full,
            language=primary_lang if raw_full else "unknown",
            detected_languages=detected_languages,
            segments=collected_segments,
            duration_seconds=round(duration, 3),
            engine=self.name,
        )

    async def transcribe(
        self,
        audio_pcm_16k: np.ndarray,
        *,
        script_mode: ScriptMode = "devanagari",
    ) -> TranscriptResult:
        """Transcribe 16 kHz mono float32 audio without blocking the event loop."""
        async with self._infer_lock:
            return await asyncio.to_thread(self._transcribe_sync, audio_pcm_16k, script_mode)
