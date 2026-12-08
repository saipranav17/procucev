"""Factory for instantiating and caching the configured STT engine."""

from __future__ import annotations

import logging

from app.core.config import get_settings
from app.stt.base import BaseSTTEngine
from app.stt.gemini_engine import GeminiSTTEngine
from app.stt.whisper_engine import WhisperSTTEngine

logger = logging.getLogger(__name__)
_engine_instance: BaseSTTEngine | None = None


def get_stt_engine() -> BaseSTTEngine:
    """Return the singleton STT engine selected by STT_ENGINE."""
    global _engine_instance
    if _engine_instance is not None:
        return _engine_instance

    settings = get_settings()
    selected = (settings.stt_engine or "whisper").lower()

    if selected == "gemini":
        logger.info("Initializing GeminiSTTEngine (model=%s)", settings.gemini_live_model)
        _engine_instance = GeminiSTTEngine(settings)
    else:
        logger.info("Initializing WhisperSTTEngine (model=%s)", settings.whisper_model)
        _engine_instance = WhisperSTTEngine(settings)

    return _engine_instance


def reset_stt_engine() -> None:
    """Clear the cached STT engine (used in tests and shutdown)."""
    global _engine_instance
    _engine_instance = None
