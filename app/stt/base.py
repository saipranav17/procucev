"""Abstract base class and data structures for STT engines."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

ScriptMode = Literal["devanagari", "hinglish"]


@dataclass(slots=True)
class TranscriptSegment:
    """Timed segment produced by an STT engine."""

    start: float
    end: float
    text: str
    language: str = "unknown"


@dataclass(slots=True)
class TranscriptResult:
    """Normalized transcription output returned by all STT engines."""

    text: str
    language: str
    detected_languages: list[str] = field(default_factory=list)
    segments: list[TranscriptSegment] = field(default_factory=list)
    duration_seconds: float = 0.0
    engine: str = "unknown"


class BaseSTTEngine(ABC):
    """Interface implemented by all speech-to-text backends."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Return a short identifier for this engine (e.g. 'whisper:small')."""

    @abstractmethod
    async def transcribe(
        self,
        audio_pcm_16k: np.ndarray,
        *,
        script_mode: ScriptMode = "devanagari",
    ) -> TranscriptResult:
        """Transcribe 16 kHz mono float32 PCM audio into text and segments."""

    async def warmup(self) -> None:
        """Optional hook to preload model weights at startup."""
        return None

    async def close(self) -> None:
        """Optional hook to release engine resources on shutdown."""
        return None
