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


class Upmixer:
    """Convert a stream of mono PCM parts to 48 kHz stereo 16-bit PCM. Keep one for each output.

    The resampler keeps its state between the parts: the parts join without a click or a gap.
    A part with another sample rate starts a new resampler.
    """

    def __init__(self) -> None:
        self._rate = 0
        self._stream: soxr.ResampleStream | None = None

    def feed(self, pcm: Pcm) -> bytes:
        out = b""
        if pcm.rate != self._rate:
            out = self.flush()
            self._rate = pcm.rate
            self._stream = soxr.ResampleStream(pcm.rate, DISCORD_RATE, 1, dtype="float32") \
                if pcm.rate != DISCORD_RATE else None
        data = np.frombuffer(pcm.data[: len(pcm.data) - len(pcm.data) % 2], dtype=np.int16).astype(np.float32) / 32768.0
        if self._stream is not None:
            data = self._stream.resample_chunk(data)
        return out + _stereo(data)

    def flush(self) -> bytes:
        """The rest of the resampler. Call it at the end of the output."""
        if self._stream is None:
            return b""
        rest = self._stream.resample_chunk(np.zeros(0, dtype=np.float32), last=True)
        self._stream = None
        self._rate = 0
        return _stereo(rest)


def _stereo(samples: np.ndarray) -> bytes:
    pcm = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
    return bytes(np.repeat(pcm, 2).tobytes())
