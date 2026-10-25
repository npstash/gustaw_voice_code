"""Spoken output and status cues (SRS.md, section 1.3).

``play(pcm)`` plays 48 kHz stereo PCM and returns when it ends.
``speak(text, language)`` makes the PCM of a text.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from voice_code_common import logs

log = logs.get("feedback")

MESSAGES = {
    "en": {
        "incomplete": "The input was incomplete. Say it again.",
        "no_command": "I did not get a command.",
        "unreachable": "Server not reachable.",
        "stopped": "Claude is stopped.",
        "busy": "Claude is busy.",
        "refused": "The server refused the command.",
        "retrying": "Please wait, retrying.",
        "delivery_failed": "Command delivery failed.",
        "empty_reply": "Claude gave no answer.",
        "error": "Error.",
    },
    "pl": {
        "incomplete": "Polecenie było niepełne. Powtórz je.",
        "no_command": "Nie rozpoznałem polecenia.",
        "unreachable": "Serwer jest niedostępny.",
        "stopped": "Claude jest zatrzymany.",
        "busy": "Claude jest zajęty.",
        "refused": "Serwer odrzucił polecenie.",
        "retrying": "Proszę czekać, ponawiam.",
        "delivery_failed": "Nie udało się dostarczyć polecenia.",
        "empty_reply": "Claude nie dał odpowiedzi.",
        "error": "Błąd.",
    },
}


def message(key: str, language: str) -> str:
    return MESSAGES.get(language, MESSAGES["en"])[key]


class Feedback:
    """Serialize all spoken output. Speak status cues while Claude works."""

    def __init__(self, play: Callable[[bytes], Awaitable[None]],
                 speak: Callable[[str, str], Awaitable[bytes]],
                 interval_s: Callable[[], float], cooldown_s: Callable[[], float],
                 clock: Callable[[], float] = time.monotonic):
        self._play = play
        self._speak = speak
        self._interval_s = interval_s
        self._cooldown_s = cooldown_s
        self._clock = clock
        self._output = asyncio.Lock()
        self.latest_status: dict | None = None
        self.language = "en"
        self._working = False
        self._timer: asyncio.Task | None = None
        self._last_on_demand = -1e9
        self._cueing = False

    @property
    def busy(self) -> bool:
        return self._output.locked()

    async def say(self, text: str, language: str | None = None) -> None:
        """Speak a text. Wait for other output to end first."""
        language = language or self.language
        pcm = await self._speak(text, language)
        async with self._output:
            log.debug("Spoken (%s): %s", language, text)
            await self._play(pcm)

    async def sound(self, pcm: bytes) -> None:
        async with self._output:
            await self._play(pcm)

    async def say_key(self, key: str) -> None:
        await self.say(message(key, self.language))

    # --- status cues ------------------------------------------------------------------

    def on_status(self, body: dict) -> None:
        """Keep only the latest status. Older statuses are not spoken."""
        self.latest_status = body

    def working(self, value: bool) -> None:
        """The server state changes to working, or from working."""
        if value == self._working:
            return
        self._working = value
        if value:
            self.latest_status = None
            self._restart_timer()
        elif self._timer is not None and not self._cueing:
            # A cue that plays now ends normally; the reply waits for it.
            self._timer.cancel()
            self._timer = None

    def _restart_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().create_task(self._narrate())

    async def _narrate(self) -> None:
        try:
            while self._working:
                await asyncio.sleep(self._interval_s())
                if not self._working:
                    return
                await self._cue("automatic")
        except asyncio.CancelledError:
            pass

    async def _cue(self, why: str) -> None:
        status = self.latest_status
        if status is None:
            return
        log.debug("Status cue (%s): %s", why, status["text"])
        self._cueing = True
        try:
            await self.say(status["text"])
        finally:
            self._cueing = False

    async def on_demand(self) -> bool:
        """You spoke while Claude works: speak the latest status at once, with a cooldown.

        The cue resets the automatic timer. Return True if a cue played.
        """
        if not self._working or self.latest_status is None or self._cueing:
            return False
        now = self._clock()
        if now - self._last_on_demand < self._cooldown_s():
            return False
        self._last_on_demand = now
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        await self._cue("on demand")
        if self._working:
            self._restart_timer()
        return True
