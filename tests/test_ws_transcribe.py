"""WebSocket real-time transcription flow tests using a mocked STT engine."""

from __future__ import annotations

import asyncio
import json

import numpy as np
from fastapi.testclient import TestClient

from app.core.database import dispose_engine
from app.main import app
from app.services.audio import TARGET_SAMPLE_RATE, float32_to_pcm16_bytes
from app.services.transliteration import apply_script_mode
from app.stt.base import BaseSTTEngine, ScriptMode, TranscriptResult, TranscriptSegment


class MockSTTEngine(BaseSTTEngine):
    """Deterministic mock STT engine returning code-mixed Hindi + English transcripts."""

    @property
    def name(self) -> str:
        return "mock:whisper-small"

    async def transcribe(
        self,
        audio_pcm_16k: np.ndarray,
        *,
        script_mode: ScriptMode = "devanagari",
    ) -> TranscriptResult:
        duration = round(audio_pcm_16k.size / float(TARGET_SAMPLE_RATE), 3)
        raw_text = "नमस्ते team, the audio pipeline works."
        formatted = apply_script_mode(raw_text, script_mode=script_mode)
        return TranscriptResult(
            text=formatted,
            language="hi",
            detected_languages=["hi", "en"],
            segments=[
                TranscriptSegment(
                    start=0.0,
                    end=duration,
                    text=formatted,
                    language="hi",
                )
            ],
            duration_seconds=duration,
            engine=self.name,
        )


def test_websocket_transcription_stream_and_autosave(monkeypatch) -> None:
    """Stream PCM16 chunks over /ws/transcribe, receive partial/final, and verify DB save on Stop."""
    asyncio.run(dispose_engine())
    mock_engine = MockSTTEngine()
    monkeypatch.setattr("app.api.ws.get_stt_engine", lambda: mock_engine)

    # 1.5 seconds of synthetic 440 Hz tone as 16 kHz PCM16
    t = np.linspace(0, 1.5, int(TARGET_SAMPLE_RATE * 1.5), endpoint=False, dtype=np.float32)
    pcm_bytes = float32_to_pcm16_bytes((0.25 * np.sin(2 * np.pi * 440 * t)).astype(np.float32))

    saved_id: str | None = None
    with TestClient(app) as client:
        try:
            with client.websocket_connect(
                "/ws/transcribe?script=hinglish&audio_format=pcm16"
            ) as ws:
                ready = ws.receive_json()
                assert ready["type"] == "ready"
                assert ready["engine"] == "mock:whisper-small"
                assert ready["script"] == "hinglish"

                # Send binary audio chunk -> expect partial transcript
                ws.send_bytes(pcm_bytes)
                partial = ws.receive_json()
                assert partial["type"] == "partial"
                assert "namaste" in partial["text"].lower()
                assert "audio pipeline works" in partial["text"]

                # Send invalid JSON control message -> expect structured error without disconnect
                ws.send_text("{not-json")
                err = ws.receive_json()
                assert err["type"] == "error"
                assert err["code"] == "invalid_json"

                # Send stop -> expect final + saved
                ws.send_text(json.dumps({"type": "stop", "title": "WS Mock Test Session"}))
                msg1 = ws.receive_json()
                msg2 = ws.receive_json()
                messages = {msg1["type"]: msg1, msg2["type"]: msg2}
                assert "final" in messages
                assert "saved" in messages
                saved_record = messages["saved"]["transcription"]
                saved_id = saved_record["id"]
                assert saved_record["title"] == "WS Mock Test Session"
                assert saved_record["engine"] == "mock:whisper-small"
                assert "hi" in saved_record["detected_languages"]
                assert "en" in saved_record["detected_languages"]

            # Verify persisted record is readable via REST API
            get_res = client.get(f"/api/transcriptions/{saved_id}")
            assert get_res.status_code == 200
            assert get_res.json()["title"] == "WS Mock Test Session"
        finally:
            if saved_id:
                client.delete(f"/api/transcriptions/{saved_id}")
            asyncio.run(dispose_engine())
