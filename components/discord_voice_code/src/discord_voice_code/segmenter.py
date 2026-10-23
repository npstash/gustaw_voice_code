"""Find the end of an utterance (SRS.md, REQ-015 to REQ-019).

The end is the first of: a packet gap (no audio packet for packet_gap_ms) or a
speech pause (non-speech frames for silence_timeout_ms). At max_utterance_ms
the utterance ends too. An utterance with less than min_utterance_ms of speech
is noise. Each end resets the segmenter.

Input: 16 kHz mono 16-bit PCM. ``is_speech(frame)`` is webrtcvad in the bot.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from voice_code_common import logs

log = logs.get("segmenter")
RATE = 16000
PRE_ROLL_MS = 300


@dataclass
class Utterance:
    audio: bytes
    speech_ms: int
    reason: str          # pause, gap or max


class Segmenter:
    def __init__(self, is_speech: Callable[[bytes], bool], *, frame_ms: int, packet_gap_ms: int,
                 silence_timeout_ms: int, min_utterance_ms: int, max_utterance_ms: int, name: str = ""):
        self.is_speech = is_speech
        self.frame_ms = frame_ms
        self.frame_bytes = RATE * frame_ms // 1000 * 2
        self.packet_gap_ms = packet_gap_ms
        self.silence_timeout_ms = silence_timeout_ms
        self.min_utterance_ms = min_utterance_ms
        self.max_utterance_ms = max_utterance_ms
        self.name = name
        self.reset()

    def reset(self) -> None:
        self._pending = b""
        self._pre_roll: deque[bytes] = deque(maxlen=max(1, PRE_ROLL_MS // self.frame_ms))
        self._frames: list[bytes] = []
        self._speech_ms = 0
        self._silence_ms = 0
        self._started_at: float | None = None
        self._last_packet: float | None = None
        self._trailing = 0

    @property
    def active(self) -> bool:
        """True from the first speech frame to the end of the utterance."""
        return self._started_at is not None

    def feed(self, pcm: bytes, now: float) -> Utterance | None:
        """Add audio that came at the time ``now`` (seconds). Return an utterance that ended, or None."""
        self._last_packet = now
        self._pending += pcm
        while len(self._pending) >= self.frame_bytes:
            frame = self._pending[: self.frame_bytes]
            self._pending = self._pending[self.frame_bytes:]
            ended = self._frame(frame, now)
            if ended is not None:
                return ended
        return None

    def _frame(self, frame: bytes, now: float) -> Utterance | None:
        speech = self.is_speech(frame)
        if not self.active:
            if not speech:
                self._pre_roll.append(frame)
                return None
            self._started_at = now
            self._frames = list(self._pre_roll)
            self._pre_roll.clear()
            log.debug("Start of utterance %s", self.name)
        self._frames.append(frame)
        if speech:
            self._speech_ms += self.frame_ms
            self._silence_ms = 0
            self._trailing = 0
        else:
            self._silence_ms += self.frame_ms
            self._trailing += 1
        if self._silence_ms >= self.silence_timeout_ms:
            return self._end("pause")
        if (now - self._started_at) * 1000 >= self.max_utterance_ms:
            return self._end("max")
        return None

    def check(self, now: float) -> Utterance | None:
        """Call this often. End the utterance at a packet gap or at the maximum length."""
        if not self.active or self._last_packet is None:
            return None
        if (now - self._last_packet) * 1000 >= self.packet_gap_ms:
            return self._end("gap")
        if (now - self._started_at) * 1000 >= self.max_utterance_ms:
            return self._end("max")
        return None

    def _end(self, reason: str) -> Utterance | None:
        frames = self._frames[: len(self._frames) - self._trailing] if self._trailing else self._frames
        speech_ms = self._speech_ms
        self.reset()
        if speech_ms < self.min_utterance_ms:
            log.debug("Noise discarded %s: %d ms of speech (%s)", self.name, speech_ms, reason)
            return None
        log.debug("End of utterance %s: %d ms of speech (%s)", self.name, speech_ms, reason)
        return Utterance(b"".join(frames), speech_ms, reason)
