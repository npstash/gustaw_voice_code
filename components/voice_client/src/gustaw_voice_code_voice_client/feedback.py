"""Spoken output and status cues.

``play(pcm)`` plays mono PCM with its sample rate (``Pcm``) and returns when it ends.
``speak(text, language)`` makes the PCM of one sentence.
The output channel ``voice`` speaks a text sentence by sentence: the speech of the next sentence is made
while the sentence before plays.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable

from gustaw_voice_code_voice_client import logs
from gustaw_voice_code_voice_client.jsontypes import JsonObject
from gustaw_voice_code_voice_client.outputs import Delivery, Output, OutputKind, Outputs
from gustaw_voice_code_voice_client.pcm import Pcm

log = logs.get("feedback")

MESSAGES = {
    "en": {
        "incomplete": "The input was incomplete. Say it again.",
        "no_command": "I did not get a command.",
        "unreachable": "Server not reachable.",
        "stopped": "The agent is stopped.",
        "busy": "The agent is busy.",
        "refused": "The server refused the command.",
        "retrying": "Please wait, retrying.",
        "delivery_failed": "Command delivery failed.",
        "session_gone": "The session was gone. Say the command again.",
        "empty_reply": "The agent gave no answer.",
        "error": "Error.",
    },
    "pl": {
        "incomplete": "Polecenie było niepełne. Powtórz je.",
        "no_command": "Nie rozpoznałem polecenia.",
        "unreachable": "Serwer jest niedostępny.",
        "stopped": "Agent jest zatrzymany.",
        "busy": "Agent jest zajęty.",
        "refused": "Serwer odrzucił polecenie.",
        "retrying": "Proszę czekać, ponawiam.",
        "delivery_failed": "Nie udało się dostarczyć polecenia.",
        "session_gone": "Sesji już nie było. Powtórz polecenie.",
        "empty_reply": "Agent nie dał odpowiedzi.",
        "error": "Błąd.",
    },
}


def message(key: str, language: str) -> str:
    return MESSAGES.get(language, MESSAGES["en"])[key]


_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n+")


def sentences(text: str) -> list[str]:
    """Cut a text into sentences: after . ! ? or … and a space, and at each line break."""
    return [part.strip() for part in _SENTENCE_END.split(text) if part and part.strip()]


class SpeechChannel:
    """The output channel ``voice``: each output is spoken, sentence by sentence, or played.

    The speech of the first sentence is made before the wait for the channel. The speech of each next
    sentence is made while the sentence before plays.
    """

    id = "voice"
    default_gap_s = 0.0

    def __init__(self, play: Callable[[Pcm], Awaitable[None]], speak: Callable[[str, str], Awaitable[Pcm]]):
        self._play = play
        self._speak = speak

    def accepts(self, output: Output) -> bool:
        return output.pcm is not None if output.kind is OutputKind.SOUND else bool(output.text.strip())

    async def prepare(self, output: Output) -> Delivery:
        if output.pcm is not None:
            pcm = output.pcm
            return lambda: self._play(pcm)
        language = output.language
        parts = sentences(output.text) or [output.text]
        first = await self._speak(parts[0], language)

        async def deliver() -> None:
            log.debug("Spoken (%s, %s): %s", output.kind, language, output.text)
            pcm = first
            for following in [*parts[1:], None]:
                upcoming: asyncio.Future[Pcm] | None = (
                    asyncio.ensure_future(self._speak(following, language)) if following is not None else None)
                try:
                    await self._play(pcm)
                except BaseException:
                    if upcoming is not None:
                        upcoming.cancel()
                    raise
                if upcoming is not None:
                    pcm = await upcoming
        return deliver


class Feedback:
    """Give the outputs of the voice client to the output channels. Speak status cues while the agent works."""

    def __init__(self, outputs: Outputs, interval_s: Callable[[], float], cooldown_s: Callable[[], float],
                 clock: Callable[[], float] = time.monotonic):
        self.outputs = outputs
        self._interval_s = interval_s
        self._cooldown_s = cooldown_s
        self._clock = clock
        self.latest_status: JsonObject | None = None
        self.language = "en"
        self._working = False
        self._timer: asyncio.Task[None] | None = None
        self._last_on_demand = -1e9
        self._cueing = False

    @property
    def busy(self) -> bool:
        return self.outputs.busy

    async def say(self, text: str, language: str | None = None, *, kind: OutputKind = OutputKind.MESSAGE) -> None:
        """Give a text to each channel that accepts its kind. Return when each channel delivered it."""
        await self.outputs.send(Output(kind, text, language or self.language))

    async def sound(self, pcm: Pcm) -> None:
        await self.outputs.send(Output(OutputKind.SOUND, pcm=pcm))

    async def say_key(self, key: str) -> None:
        await self.say(message(key, self.language))

    # --- status cues ------------------------------------------------------------------

    def on_status(self, body: JsonObject) -> None:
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
        cue = status["text"]
        if not isinstance(cue, str):
            return
        language = status.get("language")
        log.debug("Status cue (%s): %s", why, cue)
        self._cueing = True
        try:
            await self.say(cue, language if isinstance(language, str) else None, kind=OutputKind.CUE)
        finally:
            self._cueing = False

    async def on_demand(self) -> bool:
        """You spoke while the agent works: speak the latest status at once, with a cooldown.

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
