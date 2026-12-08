"""Audio decoding and resampling utilities converting streams to 16 kHz mono PCM."""

from __future__ import annotations

import io
from typing import Literal

import av
import numpy as np

TARGET_SAMPLE_RATE = 16_000


def decode_audio_to_16k_mono_pcm(
    audio_bytes: bytes,
    audio_format: Literal["auto", "webm", "ogg", "wav", "mp4", "pcm16"] = "auto",
    input_sample_rate: int = TARGET_SAMPLE_RATE,
) -> np.ndarray:
    """Decode encoded audio container bytes or raw PCM16 into 16 kHz mono float32 PCM.

    Args:
        audio_bytes: Encoded container bytes (e.g. WebM/Opus, WAV, Ogg) or raw int16 PCM.
        audio_format: Container hint or 'pcm16' for raw little-endian 16-bit PCM.
        input_sample_rate: Sample rate when audio_format is 'pcm16'.

    Returns:
        1D numpy float32 array normalized to [-1.0, 1.0] at 16,000 Hz mono.
    """
    if not audio_bytes:
        return np.zeros(0, dtype=np.float32)

    if audio_format == "pcm16":
        usable_len = len(audio_bytes) - (len(audio_bytes) % 2)
        if usable_len <= 0:
            return np.zeros(0, dtype=np.float32)
        samples = np.frombuffer(audio_bytes[:usable_len], dtype="<i2").astype(np.float32) / 32768.0
        if input_sample_rate != TARGET_SAMPLE_RATE and samples.size > 0:
            samples = _resample_linear(samples, input_sample_rate, TARGET_SAMPLE_RATE)
        return np.clip(samples, -1.0, 1.0)

    container_format = None if audio_format == "auto" else audio_format
    buffer = io.BytesIO(audio_bytes)

    resampler = av.audio.resampler.AudioResampler(
        format="fltp",
        layout="mono",
        rate=TARGET_SAMPLE_RATE,
    )

    chunks: list[np.ndarray] = []
    with av.open(buffer, mode="r", format=container_format) as container:
        audio_streams = [s for s in container.streams if s.type == "audio"]
        if not audio_streams:
            return np.zeros(0, dtype=np.float32)

        stream = audio_streams[0]
        for frame in container.decode(stream):
            resampled_frames = resampler.resample(frame)
            for out_frame in resampled_frames:
                arr = out_frame.to_ndarray()
                chunks.append(arr.reshape(-1).astype(np.float32))

        # Flush resampler tail
        for out_frame in resampler.resample(None):
            arr = out_frame.to_ndarray()
            chunks.append(arr.reshape(-1).astype(np.float32))

    if not chunks:
        return np.zeros(0, dtype=np.float32)

    pcm = np.concatenate(chunks)
    return np.clip(pcm, -1.0, 1.0)


def float32_to_pcm16_bytes(audio_pcm_16k: np.ndarray) -> bytes:
    """Convert a float32 [-1.0, 1.0] numpy array to little-endian 16-bit PCM bytes."""
    if audio_pcm_16k.size == 0:
        return b""
    clipped = np.clip(audio_pcm_16k, -1.0, 1.0)
    int16_samples = (clipped * 32767.0).astype("<i2")
    return int16_samples.tobytes()


def _resample_linear(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Lightweight linear resampler for raw PCM inputs not matching 16 kHz."""
    if src_rate == dst_rate or samples.size == 0:
        return samples
    duration = samples.size / float(src_rate)
    target_length = max(1, int(round(duration * dst_rate)))
    src_positions = np.linspace(0.0, samples.size - 1, num=samples.size, dtype=np.float64)
    dst_positions = np.linspace(0.0, samples.size - 1, num=target_length, dtype=np.float64)
    return np.interp(dst_positions, src_positions, samples).astype(np.float32)
