"""Audio formats (DESIGN.md, section 5.2).

Discord gives and takes 48 kHz stereo 16-bit PCM. The models use 16 kHz mono.
"""
from __future__ import annotations

import numpy as np
import soxr

DISCORD_RATE = 48000
MODEL_RATE = 16000
FRAME_BYTES_20MS = DISCORD_RATE // 50 * 2 * 2


class Downmixer:
    """Convert a stream of 48 kHz stereo chunks to 16 kHz mono. Keep one for each speaker."""

    def __init__(self) -> None:
        self._stream = soxr.ResampleStream(DISCORD_RATE, MODEL_RATE, 1, dtype="int16")

    def feed(self, pcm: bytes) -> bytes:
        samples = np.frombuffer(pcm[: len(pcm) - len(pcm) % 4], dtype=np.int16)
        if samples.size == 0:
            return b""
        stereo = samples.reshape(-1, 2).astype(np.int32)
        mono = ((stereo[:, 0] + stereo[:, 1]) // 2).astype(np.int16)
        return bytes(self._stream.resample_chunk(mono).tobytes())

    def flush(self) -> bytes:
        return bytes(self._stream.resample_chunk(np.zeros(0, dtype=np.int16), last=True).tobytes())


def to_discord(samples: np.ndarray, rate: int) -> bytes:
    """Convert mono float or int16 samples to 48 kHz stereo 16-bit PCM, padded to 20 ms frames."""
    data = np.asarray(samples)
    if data.dtype != np.float32:
        data = data.astype(np.float32) / (32768.0 if np.issubdtype(data.dtype, np.integer) else 1.0)
    if rate != DISCORD_RATE:
        data = soxr.resample(data, rate, DISCORD_RATE)
    pcm = np.clip(data * 32767.0, -32768, 32767).astype(np.int16)
    stereo: bytes = bytes(np.repeat(pcm, 2).tobytes())
    remainder = len(stereo) % FRAME_BYTES_20MS
    if remainder:
        stereo += b"\x00" * (FRAME_BYTES_20MS - remainder)
    return stereo


def pcm16_to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
