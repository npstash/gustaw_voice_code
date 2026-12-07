"""Tests of the voice processing logic, with fakes for the models and the VAD.

CI does not run them. Run them with: run.sh test -m voice
"""
import asyncio
import time

import pytest

from gustaw_voice_code_voice_client import guard
from gustaw_voice_code_voice_client.feedback import Feedback, sentences
from gustaw_voice_code_voice_client.pcm import Pcm
from gustaw_voice_code_voice_client.segmenter import FRAME_BYTES, Segmenter, Utterance

pytestmark = pytest.mark.voice

FRAME = FRAME_BYTES  # 32 ms of 16 kHz mono 16-bit
STEP = 0.032
SPEECH = b"\x01" * FRAME
SILENCE = b"\x00" * FRAME


def segmenter(*, silence_timeout_ms: int = 2500, max_utterance_ms: int = 90000) -> Segmenter:
    return Segmenter(lambda frame: frame[0] == 1, silence_timeout_ms=silence_timeout_ms, post_speech_ms=150,
                     min_utterance_ms=500, max_utterance_ms=max_utterance_ms)


def feed(seg: Segmenter, frames: list[bytes], start: float = 0.0) -> tuple[Utterance | None, float]:
    t = start
    for frame in frames:
        out = seg.feed(frame, t)
        t += STEP
        if out is not None:
            return out, t
    return None, t


# --- segmenter ---------------------------------------------------------------------------

def test_speech_pause_ends_utterance_and_cuts_after_the_last_speech() -> None:
    seg = segmenter()
    utterance, t = feed(seg, [SILENCE] * 5 + [SPEECH] * 40 + [SILENCE] * 100)
    assert utterance is not None
    assert utterance.reason == "pause"
    assert utterance.speech_ms == 40 * 32
    post = 16000 * 150 // 1000 * 2
    assert len(utterance.audio) == (5 + 40) * FRAME + post   # pre-roll, speech, 150 ms after it
    assert 0.0 <= t - (45 * STEP + 2.5) <= 2 * STEP          # the end comes 2.5 s after the last speech
    assert not seg.active


def test_pauses_shorter_than_the_silence_time_stay_inside() -> None:
    seg = segmenter()
    pause = int(2.4 / STEP)                                    # SAMPLE_PAUSE (2.4 s)
    utterance, _ = feed(seg, [SPEECH] * 20 + [SILENCE] * pause + [SPEECH] * 20 + [SILENCE] * 100)
    assert utterance is not None
    assert utterance.speech_ms == 40 * 32                      # one utterance with both parts


def test_packet_gap_counts_as_silence() -> None:
    seg = segmenter()
    _, t = feed(seg, [SPEECH] * 30)
    last_speech = t - STEP
    assert seg.check(last_speech + 2.0) is None
    utterance = seg.check(last_speech + 2.6)
    assert utterance is not None
    assert utterance.reason == "pause" and utterance.speech_ms == 30 * 32


def test_noise_is_discarded() -> None:
    seg = segmenter()
    utterance, _ = feed(seg, [SPEECH] * 10 + [SILENCE] * 100)
    assert utterance is None and not seg.active


def test_maximum_length_and_timer_start_at_first_speech() -> None:
    seg = segmenter(max_utterance_ms=1000)
    utterance, t = feed(seg, [SILENCE] * 100 + [SPEECH] * 200)
    assert utterance is not None
    assert utterance.reason == "max"
    assert 0.98 <= t - 100 * STEP <= 1.1     # the timer starts at the first speech, not at the silence
    again, _ = feed(seg, [SPEECH] * 30, start=t)
    assert again is None and seg.active      # a new utterance with a new timer


def test_frames_split_over_packets() -> None:
    seg = segmenter()
    data = (SPEECH * 30) + (SILENCE * 100)
    out = None
    t = 0.0
    for i in range(0, len(data), 640):                           # 20 ms packets
        out = seg.feed(data[i:i + 640], t) or out
        t += 0.02
    assert out is not None and out.speech_ms == 30 * 32


def test_reset_resets_the_vad_state() -> None:
    resets: list[int] = []
    seg = Segmenter(lambda frame: frame[0] == 1, silence_timeout_ms=2500, post_speech_ms=150,
                    min_utterance_ms=500, max_utterance_ms=90000, reset_vad=lambda: resets.append(1))
    feed(seg, [SPEECH] * 20 + [SILENCE] * 100)
    assert len(resets) >= 2                  # at start and at the end of the utterance


# --- guard ---------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,phrase,expected", [
    ("Fix the build, do it.", "do it", "Fix the build"),
    ("fix the build do it", "do it", "fix the build"),
    ("Fix the build. Do it!", "do it", "Fix the build"),
    ("Fix the build", "do it", None),
    ("do it now", "do it", None),
    ("Fix the bill, do its", "do it", None),
    ("Napraw build, zrób to.", "zrób to", "Napraw build"),
])
def test_guard(raw: str, phrase: str, expected: str | None) -> None:
    assert guard.apply(raw, phrase) == expected


# --- sentences ------------------------------------------------------------------------------

def test_sentences() -> None:
    assert sentences("First one. Second one? Third!\nFourth line") == ["First one.", "Second one?", "Third!", "Fourth line"]
    assert sentences("Version 1.5 is out. Done.") == ["Version 1.5 is out.", "Done."]
    assert sentences("  ") == []


# --- status cues ------------------------------------------------------------------------------

class Recorder:
    def __init__(self) -> None:
        self.played: list[str | tuple[str, str]] = []
        self.clock = 0.0

    async def play(self, pcm: Pcm) -> None:
        self.played.append(pcm.data.decode())
        await asyncio.sleep(0.01)

    async def speak(self, text: str, language: str) -> Pcm:
        return Pcm(f"{language}:{text}".encode(), 22050)


def make_feedback(rec: Recorder, interval: float = 0.1, cooldown: float = 0.05) -> Feedback:
    return Feedback(rec.play, rec.speak, lambda: interval, lambda: cooldown, clock=lambda: rec.clock)


def test_automatic_cues_speak_only_the_latest_status() -> None:
    async def scenario() -> list[str | tuple[str, str]]:
        rec = Recorder()
        fb = make_feedback(rec)
        fb.working(True)
        fb.on_status({"kind": "activity", "text": "reading a"})
        fb.on_status({"kind": "activity", "text": "editing b"})
        await asyncio.sleep(0.15)
        fb.on_status({"kind": "error", "text": "the API failed"})
        await asyncio.sleep(0.1)
        fb.working(False)
        await asyncio.sleep(0.15)
        return rec.played

    played = asyncio.run(scenario())
    assert played == ["en:editing b", "en:the API failed"]


def test_on_demand_cue_has_a_cooldown_and_resets_the_timer() -> None:
    async def scenario() -> tuple[bool, bool, list[str | tuple[str, str]], list[str | tuple[str, str]]]:
        rec = Recorder()
        fb = make_feedback(rec, interval=0.2, cooldown=10)
        fb.working(True)
        fb.on_status({"kind": "activity", "text": "running tests"})
        await asyncio.sleep(0.15)
        first = await fb.on_demand()
        rec.clock += 1
        second = await fb.on_demand()          # in the cooldown
        await asyncio.sleep(0.1)               # the old timer would fire at 0.2 s
        early = list(rec.played)
        await asyncio.sleep(0.15)              # a full interval after the cue
        fb.working(False)
        return first, second, early, rec.played

    first, second, early, played = asyncio.run(scenario())
    assert first is True and second is False
    assert early == ["en:running tests"]
    assert played == ["en:running tests", "en:running tests"]


def test_reply_waits_for_the_cue() -> None:
    async def scenario() -> list[str | tuple[str, str]]:
        rec = Recorder()

        async def slow_play(pcm: Pcm) -> None:
            rec.played.append(("start", pcm.data.decode()))
            await asyncio.sleep(0.05)
            rec.played.append(("end", pcm.data.decode()))

        fb = Feedback(slow_play, rec.speak, lambda: 0.02, lambda: 0)
        fb.working(True)
        fb.on_status({"kind": "activity", "text": "cue"})
        await asyncio.sleep(0.03)              # the cue plays now
        fb.working(False)
        await fb.say("the reply", "pl")
        return rec.played

    played = asyncio.run(scenario())
    assert played == [("start", "en:cue"), ("end", "en:cue"), ("start", "pl:the reply"), ("end", "pl:the reply")]


def test_reply_starts_no_earlier_than_the_grace_after_a_cue() -> None:
    async def scenario() -> tuple[float, float, float]:
        ends: dict[str, float] = {}
        starts: dict[str, float] = {}

        async def play(pcm: Pcm) -> None:
            text = pcm.data.decode()
            starts[text] = time.monotonic()
            await asyncio.sleep(0.05)
            ends[text] = time.monotonic()

        async def speak(text: str, language: str) -> Pcm:
            return Pcm(text.encode(), 22050)

        fb = Feedback(play, speak, lambda: 0.02, lambda: 0, grace_s=lambda: 0.3)
        fb.working(True)
        fb.on_status({"kind": "activity", "text": "cue"})
        await asyncio.sleep(0.03)              # the cue plays now
        fb.working(False)
        await fb.say("the reply", "en", reply=True)
        await fb.say("a notice", "en")           # no reply: no grace
        return (starts["the reply"] - ends["cue"], starts["a notice"] - ends["the reply"],
                starts["the reply"] - starts["cue"])

    after_cue, notice_gap, _ = asyncio.run(scenario())
    assert after_cue >= 0.29
    assert notice_gap < 0.2


def test_reply_without_a_cue_has_no_grace() -> None:
    async def scenario() -> float:
        started: list[float] = []

        async def play(pcm: Pcm) -> None:
            started.append(time.monotonic())

        async def speak(text: str, language: str) -> Pcm:
            return Pcm(text.encode(), 22050)

        fb = Feedback(play, speak, lambda: 10, lambda: 0, grace_s=lambda: 5)
        begin = time.monotonic()
        await fb.say("the reply", "en", reply=True)
        return started[0] - begin

    assert asyncio.run(scenario()) < 0.5


def test_text_is_spoken_sentence_by_sentence_and_the_next_is_made_while_one_plays() -> None:
    async def scenario() -> list[tuple[str, str]]:
        events: list[tuple[str, str]] = []

        async def play(pcm: Pcm) -> None:
            events.append(("play", pcm.data.decode()))
            await asyncio.sleep(0.05)
            events.append(("played", pcm.data.decode()))

        async def speak(text: str, language: str) -> Pcm:
            events.append(("make", text))
            await asyncio.sleep(0.01)
            return Pcm(text.encode(), 22050)

        fb = Feedback(play, speak, lambda: 10, lambda: 0)
        await fb.say("One. Two. Three.", "en")
        return events

    events = asyncio.run(scenario())
    assert events[:2] == [("make", "One."), ("play", "One.")]
    assert events.index(("make", "Two.")) < events.index(("played", "One."))      # made while One plays
    assert [e for e in events if e[0] == "play"] == [("play", "One."), ("play", "Two."), ("play", "Three.")]
