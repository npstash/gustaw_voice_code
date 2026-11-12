"""Voice capture with Pycord (DESIGN.md, section 5.2).

Pycord calls the sink from its own thread. The sink gives each chunk of
48 kHz stereo PCM to the event loop of the bot.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import cast

import discord
from discord.sinks import Sink

from voice_code_common import logs

log = logs.get("voice_capture")


class ForwardSink(Sink):
    """Give each packet to ``on_audio(user_id, pcm, time)`` in the event loop."""

    def __init__(self, loop: asyncio.AbstractEventLoop, on_audio: Callable[[int, bytes, float], None]):
        super().__init__()
        self.loop = loop
        self.on_audio = on_audio
        self.packets = 0

    def write(self, data: object, user: object) -> None:  # noqa: D401 - Pycord interface
        if user is None:
            return
        pcm = cast(bytes, getattr(data, "pcm", data))
        if not pcm:
            return
        self.packets += 1
        user_id = cast(int, getattr(user, "id", user))
        now = time.monotonic()
        try:
            self.loop.call_soon_threadsafe(self.on_audio, int(user_id), bytes(pcm), now)
        except RuntimeError:
            pass

    def cleanup(self) -> None:
        self.finished = True


class BufferSource(discord.AudioSource):
    """Play 48 kHz stereo PCM from memory."""

    FRAME = 3840

    def __init__(self, pcm: bytes):
        self.pcm = pcm
        self.offset = 0

    def read(self) -> bytes:
        frame = self.pcm[self.offset:self.offset + self.FRAME]
        self.offset += self.FRAME
        if len(frame) < self.FRAME:
            return b""
        return frame

    def is_opus(self) -> bool:
        return False
