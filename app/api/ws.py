"""WebSocket endpoint (/ws/transcribe) for real-time multilingual speech-to-text."""

from __future__ import annotations

import json
import logging
import time
from typing import Literal, cast

import numpy as np
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.rate_limit import WebSocketRateLimiter
from app.schemas.transcription import (
    TranscriptionCreate,
    TranscriptionRead,
    TranscriptionSegmentCreate,
)
from app.services import transcription_service
from app.services.audio import TARGET_SAMPLE_RATE, decode_audio_to_16k_mono_pcm
from app.services.transliteration import infer_languages
from app.stt.base import ScriptMode
from app.stt.factory import get_stt_engine

logger = logging.getLogger(__name__)
router = APIRouter(tags=["WebSocket Transcription"])

AudioFormat = Literal["auto", "webm", "ogg", "wav", "mp4", "pcm16"]

_rate_limiter: WebSocketRateLimiter | None = None


def get_ws_rate_limiter() -> WebSocketRateLimiter:
    """Return singleton WebSocket rate limiter configured from settings."""
    global _rate_limiter
    if _rate_limiter is None:
        settings = get_settings()
        _rate_limiter = WebSocketRateLimiter(
            max_connections_per_ip=settings.ws_max_connections_per_ip,
            max_messages_per_minute=settings.ws_max_messages_per_minute,
        )
    return _rate_limiter


async def _send_error(websocket: WebSocket, code: str, message: str) -> None:
    """Send a structured JSON error payload over WebSocket."""
    try:
        await websocket.send_json({"type": "error", "code": code, "message": message})
    except Exception:
        pass


def _resolve_client_ip(websocket: WebSocket) -> str:
    """Resolve the real client IP, honoring proxy headers.

    Behind reverse proxies (Render, Hugging Face, etc.) ``websocket.client.host``
    is the proxy's address, which is identical for every user. Using it for the
    per-IP connection limit would make it a global limit, so prefer the
    client address the proxy forwards in ``X-Forwarded-For`` (first hop).
    """
    forwarded = websocket.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    real_ip = websocket.headers.get("x-real-ip")
    if real_ip and real_ip.strip():
        return real_ip.strip()
    return websocket.client.host if websocket.client else "unknown"


@router.websocket("/ws/transcribe")
async def websocket_transcribe(websocket: WebSocket) -> None:
    """Stream microphone audio chunks and emit live partial/final transcripts."""
    settings = get_settings()
    limiter = get_ws_rate_limiter()
    client_ip = _resolve_client_ip(websocket)
    conn_key = f"{client_ip}:{id(websocket)}"

    # Accept first so a failed handshake never leaks a connection slot.
    await websocket.accept()

    if not limiter.acquire_connection(client_ip):
        await _send_error(
            websocket,
            "too_many_connections",
            "Too many active transcription connections from your IP.",
        )
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    query_script = websocket.query_params.get("script", "devanagari").lower()
    script_mode: ScriptMode = "hinglish" if query_script == "hinglish" else "devanagari"
    query_fmt = websocket.query_params.get("audio_format", "auto").lower()
    audio_format: AudioFormat = (
        cast(AudioFormat, query_fmt)
        if query_fmt in ("auto", "webm", "ogg", "wav", "mp4", "pcm16")
        else "auto"
    )
    try:
        input_sample_rate = int(websocket.query_params.get("sample_rate", str(TARGET_SAMPLE_RATE)))
    except ValueError:
        input_sample_rate = TARGET_SAMPLE_RATE

    try:
        engine = get_stt_engine()
    except Exception as exc:
        logger.exception("Failed to initialize STT engine: %s", exc)
        await _send_error(websocket, "engine_init_failed", str(exc))
        await websocket.close(code=status.WS_1011_INTERNAL_ERROR)
        limiter.release_connection(client_ip)
        return

    await websocket.send_json(
        {
            "type": "ready",
            "engine": engine.name,
            "script": script_mode,
            "audio_format": audio_format,
        }
    )

    raw_buffer = bytearray()
    pcm_samples = np.zeros(0, dtype=np.float32)
    committed_samples = 0
    final_segments: list[TranscriptionSegmentCreate] = []
    last_transcribe_at = 0.0

    def _decode_current_buffer() -> np.ndarray:
        if audio_format == "pcm16":
            return pcm_samples
        return decode_audio_to_16k_mono_pcm(
            bytes(raw_buffer),
            audio_format=audio_format,
            input_sample_rate=input_sample_rate,
        )

    async def _process_uncommitted(is_final_flush: bool = False) -> np.ndarray:
        nonlocal committed_samples, last_transcribe_at
        full_pcm = _decode_current_buffer()
        uncommitted = full_pcm[committed_samples:]
        min_samples = int(TARGET_SAMPLE_RATE * (0.25 if is_final_flush else 1.0))

        if uncommitted.size < min_samples:
            return full_pcm

        result = await engine.transcribe(uncommitted, script_mode=script_mode)
        last_transcribe_at = time.monotonic()
        offset_sec = committed_samples / float(TARGET_SAMPLE_RATE)
        total_sec = round(full_pcm.size / float(TARGET_SAMPLE_RATE), 3)

        if is_final_flush:
            segments = result.segments
            if not segments and result.text:
                from app.stt.base import TranscriptSegment

                segments = [
                    TranscriptSegment(
                        start=0.0,
                        end=round(uncommitted.size / float(TARGET_SAMPLE_RATE), 3),
                        text=result.text,
                        language=result.language,
                    )
                ]

            for seg in segments:
                seg_start = round(offset_sec + seg.start, 3)
                seg_end = round(offset_sec + seg.end, 3)
                final_segments.append(
                    TranscriptionSegmentCreate(
                        start=seg_start,
                        end=seg_end,
                        text=seg.text,
                        language=seg.language,
                    )
                )
                await websocket.send_json(
                    {
                        "type": "final",
                        "text": seg.text,
                        "language": seg.language,
                        "timestamp": seg_end,
                        "start": seg_start,
                        "end": seg_end,
                    }
                )
            committed_samples = full_pcm.size
            return full_pcm

        # Streaming pass: finalize older completed segments when multiple segments exist
        # or when the uncommitted window exceeds 10 seconds with trailing silence.
        uncommitted_sec = uncommitted.size / float(TARGET_SAMPLE_RATE)
        segments = result.segments

        if len(segments) > 1:
            for seg in segments[:-1]:
                seg_start = round(offset_sec + seg.start, 3)
                seg_end = round(offset_sec + seg.end, 3)
                final_segments.append(
                    TranscriptionSegmentCreate(
                        start=seg_start,
                        end=seg_end,
                        text=seg.text,
                        language=seg.language,
                    )
                )
                await websocket.send_json(
                    {
                        "type": "final",
                        "text": seg.text,
                        "language": seg.language,
                        "timestamp": seg_end,
                        "start": seg_start,
                        "end": seg_end,
                    }
                )
            last_committed_end = segments[-2].end
            committed_samples += int(last_committed_end * TARGET_SAMPLE_RATE)
            tail = segments[-1]
            await websocket.send_json(
                {
                    "type": "partial",
                    "text": tail.text,
                    "language": tail.language,
                    "timestamp": total_sec,
                }
            )
        elif len(segments) == 1 and uncommitted_sec >= 10.0 and segments[0].end < uncommitted_sec - 1.5:
            seg = segments[0]
            seg_start = round(offset_sec + seg.start, 3)
            seg_end = round(offset_sec + seg.end, 3)
            final_segments.append(
                TranscriptionSegmentCreate(
                    start=seg_start,
                    end=seg_end,
                    text=seg.text,
                    language=seg.language,
                )
            )
            await websocket.send_json(
                {
                    "type": "final",
                    "text": seg.text,
                    "language": seg.language,
                    "timestamp": seg_end,
                    "start": seg_start,
                    "end": seg_end,
                }
            )
            committed_samples += int(seg.end * TARGET_SAMPLE_RATE)
        elif result.text:
            await websocket.send_json(
                {
                    "type": "partial",
                    "text": result.text,
                    "language": result.language,
                    "timestamp": total_sec,
                }
            )

        return full_pcm

    def _reset_session_buffers() -> None:
        nonlocal raw_buffer, pcm_samples, committed_samples, final_segments
        raw_buffer = bytearray()
        pcm_samples = np.zeros(0, dtype=np.float32)
        committed_samples = 0
        final_segments = []

    try:
        while True:
            message = await websocket.receive()
            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                break

            if not limiter.allow_message(conn_key):
                await _send_error(
                    websocket,
                    "rate_limit_exceeded",
                    "Too many WebSocket messages per minute. Slow down chunk rate.",
                )
                continue

            chunk_bytes = message.get("bytes")
            text_payload = message.get("text")

            if chunk_bytes is not None:
                if len(chunk_bytes) > settings.ws_max_chunk_bytes:
                    await _send_error(
                        websocket,
                        "chunk_too_large",
                        f"Audio chunk exceeds limit of {settings.ws_max_chunk_bytes} bytes.",
                    )
                    continue

                if len(raw_buffer) + len(chunk_bytes) > settings.ws_max_session_bytes:
                    await _send_error(
                        websocket,
                        "session_limit_exceeded",
                        "Maximum session audio buffer size exceeded. Stopping recording.",
                    )
                    await websocket.close(code=status.WS_1009_MESSAGE_TOO_BIG)
                    break

                if audio_format == "pcm16":
                    raw_buffer.extend(chunk_bytes)
                    decoded_chunk = decode_audio_to_16k_mono_pcm(
                        chunk_bytes,
                        audio_format="pcm16",
                        input_sample_rate=input_sample_rate,
                    )
                    if decoded_chunk.size > 0:
                        pcm_samples = np.concatenate([pcm_samples, decoded_chunk])
                else:
                    raw_buffer.extend(chunk_bytes)

                # Throttle inference slightly to avoid redundant work on rapid small bursts
                if time.monotonic() - last_transcribe_at >= 0.7:
                    try:
                        await _process_uncommitted(is_final_flush=False)
                    except Exception as exc:
                        logger.warning("Audio decode/transcribe error on chunk: %s", exc)
                        await _send_error(
                            websocket,
                            "transcription_error",
                            f"Failed to process audio chunk: {exc}",
                        )

            elif text_payload is not None:
                try:
                    data = json.loads(text_payload)
                except json.JSONDecodeError:
                    await _send_error(websocket, "invalid_json", "Control message must be valid JSON.")
                    continue

                action = str(data.get("type", "")).lower()
                if action == "ping":
                    await websocket.send_json({"type": "pong"})
                elif action == "config":
                    requested_script = str(data.get("script", script_mode)).lower()
                    if requested_script in ("devanagari", "hinglish"):
                        script_mode = cast(ScriptMode, requested_script)
                    requested_fmt = str(data.get("audio_format", audio_format)).lower()
                    if requested_fmt in ("auto", "webm", "ogg", "wav", "mp4", "pcm16"):
                        audio_format = cast(AudioFormat, requested_fmt)
                    await websocket.send_json(
                        {
                            "type": "config_ack",
                            "script": script_mode,
                            "audio_format": audio_format,
                        }
                    )
                elif action == "stop":
                    requested_title = data.get("title")
                    try:
                        full_pcm = await _process_uncommitted(is_final_flush=True)
                    except Exception as exc:
                        logger.exception("Final flush failed on stop: %s", exc)
                        await _send_error(
                            websocket,
                            "engine_failure",
                            f"Transcription engine failed on stop: {exc}",
                        )
                        _reset_session_buffers()
                        continue

                    full_text = " ".join(seg.text for seg in final_segments).strip()
                    duration_sec = round(full_pcm.size / float(TARGET_SAMPLE_RATE), 3)

                    if full_text:
                        langs: list[str] = []
                        for seg in final_segments:
                            if seg.language and seg.language != "unknown" and seg.language not in langs:
                                langs.append(seg.language)
                        for inferred in infer_languages(full_text):
                            if inferred != "unknown" and inferred not in langs:
                                langs.append(inferred)

                        payload = TranscriptionCreate(
                            title=requested_title if isinstance(requested_title, str) else None,
                            text=full_text,
                            detected_languages=langs or ["unknown"],
                            engine=engine.name,
                            duration_seconds=duration_sec,
                            segments=final_segments,
                        )
                        session_factory = get_session_factory()
                        async with session_factory() as db:
                            saved = await transcription_service.create_transcription(db, payload)
                            saved_schema = TranscriptionRead.model_validate(saved)

                        await websocket.send_json(
                            {
                                "type": "saved",
                                "saved": True,
                                "transcription": saved_schema.model_dump(mode="json"),
                            }
                        )
                    else:
                        await websocket.send_json(
                            {
                                "type": "stopped",
                                "saved": False,
                                "reason": "No speech detected.",
                            }
                        )

                    _reset_session_buffers()
                else:
                    await _send_error(websocket, "unknown_action", f"Unsupported action '{action}'.")

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected: %s", client_ip)
    except Exception as exc:
        logger.exception("Unexpected WebSocket error for %s: %s", client_ip, exc)
        await _send_error(websocket, "internal_error", "Unexpected transcription server error.")
    finally:
        limiter.clear_connection(conn_key)
        limiter.release_connection(client_ip)
