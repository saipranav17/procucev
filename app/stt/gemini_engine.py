"""Gemini Live API speech-to-text engine implementing BaseSTTEngine."""

from __future__ import annotations

import asyncio
import logging

import numpy as np
from google import genai
from google.genai import types

from app.core.config import Settings
from app.services.audio import TARGET_SAMPLE_RATE, float32_to_pcm16_bytes
from app.services.transliteration import apply_script_mode, infer_languages
from app.stt.base import BaseSTTEngine, ScriptMode, TranscriptResult, TranscriptSegment

logger = logging.getLogger(__name__)


class GeminiSTTEngine(BaseSTTEngine):
    """Speech-to-text backend powered by the Gemini Live API (free tier friendly)."""

    def __init__(self, settings: Settings) -> None:
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY must be set when STT_ENGINE=gemini.")
        self._model = settings.gemini_live_model
        self._client = genai.Client(api_key=settings.gemini_api_key)
        self._infer_lock = asyncio.Lock()

    @property
    def name(self) -> str:
        """Return engine identifier including the configured Gemini Live model."""
        return f"gemini:{self._model}"

    async def transcribe(
        self,
        audio_pcm_16k: np.ndarray,
        *,
        script_mode: ScriptMode = "devanagari",
    ) -> TranscriptResult:
        """Stream 16 kHz mono PCM audio through Gemini Live API and return transcript."""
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

        # Basic energy VAD gate to avoid sending pure silence to Gemini Live API
        rms = float(np.sqrt(np.mean(np.square(audio_pcm_16k))))
        if rms < 0.002:
            return TranscriptResult(
                text="",
                language="unknown",
                detected_languages=[],
                segments=[],
                duration_seconds=duration,
                engine=self.name,
            )

        pcm_bytes = float32_to_pcm16_bytes(audio_pcm_16k)
        script_instruction = (
            "Write Hindi words in Romanized Hinglish (Latin script) and English words in English."
            if script_mode == "hinglish"
            else "Write Hindi words in Devanagari script and English words in English."
        )
        system_instruction = (
            "You are a verbatim multilingual speech-to-text transcriber for code-mixed Hindi and English. "
            f"{script_instruction} "
            "Output ONLY the exact spoken transcript text with no commentary, labels, or translations. "
            "If the audio contains only silence or noise, output an empty string."
        )

        config = types.LiveConnectConfig(
            response_modalities=["TEXT"],
            system_instruction=system_instruction,
            input_audio_transcription=types.AudioTranscriptionConfig(),
        )

        async with self._infer_lock:
            transcript_parts: list[str] = []
            input_transcription_parts: list[str] = []

            async with self._client.aio.live.connect(model=self._model, config=config) as session:
                chunk_size = 32_000  # ~1s of 16 kHz int16 PCM
                for offset in range(0, len(pcm_bytes), chunk_size):
                    await session.send_realtime_input(
                        audio=types.Blob(
                            data=pcm_bytes[offset : offset + chunk_size],
                            mime_type="audio/pcm;rate=16000",
                        )
                    )
                await session.send_realtime_input(audio_stream_end=True)

                async for message in session.receive():
                    server_content = getattr(message, "server_content", None)
                    if server_content is None:
                        continue

                    in_tx = getattr(server_content, "input_transcription", None)
                    if in_tx and getattr(in_tx, "text", None):
                        input_transcription_parts.append(in_tx.text)

                    model_turn = getattr(server_content, "model_turn", None)
                    if model_turn and getattr(model_turn, "parts", None):
                        for part in model_turn.parts:
                            part_text = getattr(part, "text", None)
                            if part_text:
                                transcript_parts.append(part_text)

                    if getattr(server_content, "turn_complete", False):
                        break

        raw_text = "".join(transcript_parts).strip() or "".join(input_transcription_parts).strip()
        if not raw_text:
            return TranscriptResult(
                text="",
                language="unknown",
                detected_languages=[],
                segments=[],
                duration_seconds=round(duration, 3),
                engine=self.name,
            )

        formatted = apply_script_mode(raw_text, script_mode=script_mode)
        detected_languages = infer_languages(raw_text)
        primary_lang = detected_languages[0] if detected_languages else "unknown"
        segment = TranscriptSegment(
            start=0.0,
            end=round(duration, 3),
            text=formatted,
            language=primary_lang,
        )

        return TranscriptResult(
            text=formatted,
            language=primary_lang,
            detected_languages=detected_languages,
            segments=[segment],
            duration_seconds=round(duration, 3),
            engine=self.name,
        )
