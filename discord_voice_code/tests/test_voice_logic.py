"""Tests of the voice processing logic, with fakes for the models and the VAD.

CI does not run them (DESIGN.md, section 12.7). Run them with: run.sh test -m voice
"""
import asyncio

import pytest

from discord_voice_code import guard, repair
from discord_voice_code.feedback import Feedback
from discord_voice_code.segmenter import Segmenter

pytestmark = pytest.mark.voice

FRAME = 640          # 20 ms of 16 kHz mono 16-bit
SPEECH = b"\x01" * FRAME
SILENCE = b"\x00" * FRAME


def segmenter(**changes):
    params = dict(frame_ms=20, packet_gap_ms=2000, silence_timeout_ms=2000,
                  min_utterance_ms=500, max_utterance_ms=90000)
    params.update(changes)
    return Segmenter(lambda frame: frame[0] == 1, **params)


def feed(seg, frames, start=0.0):
    t = start
    for frame in frames:
        out = seg.feed(frame, t)
        t += 0.02
        if out is not None:
            return out, t
    return None, t


# --- segmenter ---------------------------------------------------------------------------

def test_speech_pause_ends_utterance_without_trailing_silence():
    seg = segmenter()
    utterance, _ = feed(seg, [SILENCE] * 5 + [SPEECH] * 50 + [SILENCE] * 100)
    assert utterance.reason == "pause"
    assert utterance.speech_ms == 1000
    assert len(utterance.audio) == (5 + 50) * FRAME        # pre-roll + speech, no trailing silence
    assert not seg.active


def test_packet_gap_ends_utterance():
    seg = segmenter()
    _, t = feed(seg, [SPEECH] * 30)
    assert seg.check(t + 1.0) is None
    utterance = seg.check(t + 2.1)
    assert utterance.reason == "gap" and utterance.speech_ms == 600


def test_noise_is_discarded():
    seg = segmenter()
    utterance, _ = feed(seg, [SPEECH] * 20 + [SILENCE] * 100)
    assert utterance is None and not seg.active


def test_maximum_length_and_timer_start_at_first_speech():
    seg = segmenter(max_utterance_ms=1000)
    utterance, t = feed(seg, [SILENCE] * 100 + [SPEECH] * 200)
    assert utterance.reason == "max"
    assert 0.98 <= t - 2.0 <= 1.1          # the timer starts at the first speech, not at the silence
    again, _ = feed(seg, [SPEECH] * 30, start=t)
    assert again is None and seg.active   # a new utterance with a new timer


def test_frames_split_over_packets():
    seg = segmenter()
    data = (SPEECH * 30) + (SILENCE * 101)
    out = None
    t = 0.0
    for i in range(0, len(data), 1000):
        out = seg.feed(data[i:i + 1000], t) or out
        t += 0.03
    assert out is not None and out.speech_ms == 600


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
def test_guard(raw, phrase, expected):
    assert guard.apply(raw, phrase) == expected


# --- repair ---------------------------------------------------------------------------------

def test_repair_prompt_and_context_fit():
    turns = repair.Turns(3)
    for i in range(5):
        turns.add(f"command {i}", f"reply {i}")
    recent = turns.recent()
    assert [t.command for t in recent] == ["command 2", "command 3", "command 4"]
    messages = repair.build_messages("git pusch the brunch", recent, "en")
    assert messages[0]["role"] == "system" and "never add intent" in messages[0]["content"].lower()
    assert "command 2" in messages[1]["content"] and messages[1]["content"].endswith("git pusch the brunch")
    words = lambda text: len(text.split())
    full = repair.fit_messages(messages, words, 10_000)
    assert "command 2" in full[1]["content"]
    small = repair.fit_messages(messages, words, sum(words(m["content"]) + 8 for m in full) - 1)
    assert "command 2" not in small[1]["content"] and "command 4" in small[1]["content"]
    none = repair.fit_messages(messages, words, 1)
    assert "command" not in none[1]["content"] and none[1]["content"].endswith("git pusch the brunch")
    assert all(m["role"] != "_meta" for m in none)
    polish = repair.build_messages("zrób komit", [], "pl")
    assert "Poprawiasz" in polish[0]["content"]


@pytest.mark.parametrize("output,expected", [
    ("Push the branch.", "Push the branch."),
    ('"Push the branch."\nThis is the cleaned command.', "Push the branch."),
    ("-", ""),
    ("  ", ""),
    ("—", ""),
])
def test_repair_output(output, expected):
    assert repair.clean_output(output) == expected


# --- status cues ------------------------------------------------------------------------------

class Recorder:
    def __init__(self):
        self.played = []
        self.clock = 0.0

    async def play(self, pcm):
        self.played.append(pcm.decode())
        await asyncio.sleep(0.01)

    async def speak(self, text, language):
        return f"{language}:{text}".encode()


def make_feedback(rec, interval=0.1, cooldown=0.05):
    return Feedback(rec.play, rec.speak, lambda: interval, lambda: cooldown, clock=lambda: rec.clock)


def test_automatic_cues_speak_only_the_latest_status():
    async def scenario():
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


def test_on_demand_cue_has_a_cooldown_and_resets_the_timer():
    async def scenario():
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


def test_reply_waits_for_the_cue():
    async def scenario():
        rec = Recorder()

        async def slow_play(pcm):
            rec.played.append(("start", pcm.decode()))
            await asyncio.sleep(0.05)
            rec.played.append(("end", pcm.decode()))

        fb = Feedback(slow_play, rec.speak, lambda: 0.02, lambda: 0)
        fb.working(True)
        fb.on_status({"kind": "activity", "text": "cue"})
        await asyncio.sleep(0.03)              # the cue plays now
        fb.working(False)
        await fb.say("the reply", "pl")
        return rec.played

    played = asyncio.run(scenario())
    assert played == [("start", "en:cue"), ("end", "en:cue"), ("start", "pl:the reply"), ("end", "pl:the reply")]
