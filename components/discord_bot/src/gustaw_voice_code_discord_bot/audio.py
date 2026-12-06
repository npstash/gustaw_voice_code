"""The audio formats of Discord.

Discord gives and takes 48 kHz stereo 16-bit PCM. voice_client takes 16 kHz mono and gives mono
PCM with its sample rate.
"""
from __future__ import annotations

import numpy as np
import soxr

from gustaw_voice_code_voice_client.pcm import MODEL_RATE, Pcm

DISCORD_RATE = 48000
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


def to_discord(pcm: Pcm) -> bytes:
    """Convert mono 16-bit PCM to 48 kHz stereo 16-bit PCM, padded to 20 ms frames."""
    if not pcm.data:
        return b""
    data = np.frombuffer(pcm.data, dtype=np.int16).astype(np.float32) / 32768.0
    if pcm.rate != DISCORD_RATE:
        data = soxr.resample(data, pcm.rate, DISCORD_RATE)
    samples = np.clip(data * 32767.0, -32768, 32767).astype(np.int16)
    stereo: bytes = bytes(np.repeat(samples, 2).tobytes())
    remainder = len(stereo) % FRAME_BYTES_20MS
    if remainder:
        stereo += b"\x00" * (FRAME_BYTES_20MS - remainder)
    return stereo
