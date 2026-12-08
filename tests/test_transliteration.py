"""Unit tests for Hindi/Hinglish transliteration and 16 kHz mono audio decoding."""

from __future__ import annotations

import io

import av
import numpy as np

from app.services.audio import TARGET_SAMPLE_RATE, decode_audio_to_16k_mono_pcm, float32_to_pcm16_bytes
from app.services.transliteration import apply_script_mode, devanagari_to_hinglish, infer_languages


def test_devanagari_to_hinglish_preserves_english() -> None:
    """Mixed Hindi + English text should transliterate Devanagari while keeping English intact."""
    source = "नमस्ते दोस्तों, today API review at 4 PM।"
    result = devanagari_to_hinglish(source)
    assert "namaste" in result.lower()
    assert "today API review at 4 PM." in result
    assert apply_script_mode(source, script_mode="devanagari") == source


def test_infer_languages_code_mixed() -> None:
    """Code-mixed text should detect both Hindi and English."""
    langs = infer_languages("नमस्ते, let us start the meeting", primary_language="hi")
    assert "hi" in langs
    assert "en" in langs


def test_decode_wav_and_pcm16_to_16k_mono() -> None:
    """Audio decoder should normalize stereo 48 kHz WAV and raw PCM16 to 16 kHz mono float32."""
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="wav") as container:
        stream = container.add_stream("pcm_s16le", rate=48_000, layout="stereo")
        mono = (np.sin(2 * np.pi * 440 * np.arange(48_000) / 48_000) * 12_000).astype(np.int16)
        interleaved = np.column_stack([mono, mono]).reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(interleaved, format="s16", layout="stereo")
        frame.sample_rate = 48_000
        for pkt in stream.encode(frame):
            container.mux(pkt)
        for pkt in stream.encode(None):
            container.mux(pkt)

    decoded_wav = decode_audio_to_16k_mono_pcm(buf.getvalue(), audio_format="wav")
    assert decoded_wav.ndim == 1
    assert decoded_wav.dtype == np.float32
    assert abs(decoded_wav.size - TARGET_SAMPLE_RATE) < 100

    raw_pcm = float32_to_pcm16_bytes(decoded_wav)
    decoded_pcm = decode_audio_to_16k_mono_pcm(raw_pcm, audio_format="pcm16")
    assert decoded_pcm.size == decoded_wav.size
