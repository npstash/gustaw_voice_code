"""The flow of the bot without Discord and without models: fakes for the models, the fake Agent Broker.

CI does not run these tests. They need the audio requirements.
Run them with: run.sh test -m voice
"""
import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.voice
pytest.importorskip("discord")
pytest.importorskip("soxr")

from gustaw_voice_code_voice_client import settings  # noqa: E402
from gustaw_voice_code_discord_bot import bot as bot_module  # noqa: E402
from gustaw_voice_code_voice_client.segmenter import Utterance  # noqa: E402
from gustaw_agent_broker_client import LogEvent, LogLevel, ReplyEvent, SessionState  # noqa: E402
from gustaw_voice_code_voice_client.agent_client import DeliveryFailed  # noqa: E402
from gustaw_voice_code_voice_client import logs  # noqa: E402
from gustaw_voice_code_voice_client.jsontypes import JsonObject, JsonValue  # noqa: E402
from gustaw_voice_code_voice_client.vault import FakeSecrets  # noqa: E402

from broker_fake import PASSWORD, USERNAME, ScriptedBroker, make_tls_files  # noqa: E402

VOICE_CHANNEL = 222
TEXT_CHANNEL = 555


class FakeVoices:
    def __init__(self) -> None:
        self.loaded: set[str] = set()
        self.loads: list[list[str]] = []

    def load(self, languages_to_paths: Mapping[str, Path]) -> None:
        self.loaded |= set(languages_to_paths)
        self.loads.append(sorted(languages_to_paths))

    def languages(self) -> set[str]:
        return set(self.loaded)

    def speak(self, text: str, language: str) -> bytes:
        return f"{language}|{text}".encode()


class FakeTranscriber:
    def __init__(self) -> None:
        self.raw_text = "git push the branch"

    def load(self) -> None:
        pass

    def transcribe(self, pcm16k: bytes) -> tuple[str, str | None]:
        return self.raw_text, "en"


class RigBot(bot_module.VoiceBot):
    """The bot with the fakes of the test."""

    posted: list[str]                 # the text that the bot writes into the text channel
    fake_voices: FakeVoices
    fake_transcriber: FakeTranscriber


def said(spoken: list[str], text: str, language: str = "en") -> bool:
    """True if the sentences of the text were spoken one after the other."""
    from gustaw_voice_code_voice_client.feedback import sentences

    parts = [f"{language}|{s}" for s in sentences(text)]
    return any(spoken[i:i + len(parts)] == parts for i in range(len(spoken)))


def script(command_id: str, text: str, mode: str) -> list[tuple[str, JsonObject]]:
    language = "pl" if "polsku" in text else "en"
    return [("status", {"kind": "activity", "text": "editing a.py"}),
            ("reply", {"command_id": command_id, "message": f"reply to {text}", "language": language})]


async def make(tmp_path: Path, **changes: JsonValue) -> tuple[RigBot, ScriptedBroker, list[str]]:
    logs.setup({}, None, settings.COMPONENTS)
    server = ScriptedBroker(make_tls_files(tmp_path / "tls"), script=script)
    await server.start()
    settings.STATE_FILE = tmp_path / "state" / "agents.json"     # not the state file of the machine
    path = tmp_path / "config.yaml"
    path.write_text(settings.CONFIG_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    conf = settings.load(path, None)
    conf.set("server.url", server.url)
    conf.set("server.ca_file", server.tls.cert.as_posix())
    conf.set("discord.voice_channel_id", VOICE_CHANNEL)
    conf.set("discord.text_channel_id", TEXT_CHANNEL)
    conf.set("discord.allowed_user_ids", ["7"])
    for key, value in changes.items():
        conf.set(key.replace("__", "."), value)
    bot = RigBot(conf, FakeSecrets({"broker_username": USERNAME, "broker_password": PASSWORD,
                                                 "discord_bot_token": "x"}))
    spoken: list[str] = []
    from gustaw_voice_code_voice_client import sounds
    names = {sounds.listen_sound(): "<listen>", sounds.work_sound(): "<work>", sounds.sent_sound(): "<sent>"}

    async def play(pcm: bytes) -> None:
        spoken.append(pcm.decode() if pcm[:3] in (b"en|", b"pl|") else names[pcm])
        await asyncio.sleep(0.005)

    bot.feedback._play = play
    bot.posted = []        # the text that the bot writes into the text channel

    async def post(text: str, **kwargs: object) -> None:
        bot.posted.append(text)

    chat = SimpleNamespace(id=TEXT_CHANNEL, send=post)
    bot.bot = SimpleNamespace(user=SimpleNamespace(id=999), guilds=[], get_channel={TEXT_CHANNEL: chat}.get)
    bot.fake_voices = FakeVoices()
    bot.voices = bot.fake_voices
    bot.voices.load({"en": Path("en.onnx"), "pl": Path("pl.onnx")})   # all voices at start
    bot.fake_transcriber = FakeTranscriber()
    bot.transcriber = bot.fake_transcriber
    setattr(bot, "load_models", lambda: None)              # no real models in these tests
    await bot.server.start()
    await bot.server.wait_state(lambda s: s is not None, 5)
    bot._tasks.append(asyncio.get_running_loop().create_task(bot._pipeline()))
    return bot, server, spoken


async def finish(bot: RigBot, server: ScriptedBroker) -> None:
    for task in bot._tasks:
        task.cancel()
    await bot.server.close()
    await server.stop()


async def wait_listening(bot: RigBot, timeout: float = 5.0) -> None:
    for _ in range(int(timeout / 0.01)):
        if bot.state == bot_module.LISTENING and bot._jobs.empty() and not bot._pipeline_busy:
            await asyncio.sleep(0.05)
            if bot.state == bot_module.LISTENING:
                return
        await asyncio.sleep(0.01)
    raise AssertionError(f"state {bot.state}")


def test_spoken_command_is_sent_unchanged_and_the_reply_spoken(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[JsonObject], list[str], list[str]]:
        bot, server, spoken = await make(tmp_path)
        try:
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            assert bot.state == bot_module.WORKING
            await wait_listening(bot)
            return server.commands, spoken, bot.posted
        finally:
            await finish(bot, server)

    commands, spoken, posted = asyncio.run(scenario())
    assert [(c["text"], c["mode"]) for c in commands] == [("git push the branch", "voice")]
    assert "en|reply to git push the branch" in spoken
    assert spoken[0] == "<work>" and spoken[-1] == "<listen>"      # sound 2 first, sound 1 last
    assert spoken.count("<sent>") == 1 and spoken.index("<sent>") > 0   # sound 3 after the send
    assert posted == ["reply to git push the branch"]


def test_reply_in_another_language_uses_its_voice_without_a_load(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[str], list[list[str]], str]:
        bot, server, spoken = await make(tmp_path)
        try:
            bot.fake_transcriber.raw_text = "odpowiedz po polsku"
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            return spoken, bot.fake_voices.loads, bot.language
        finally:
            await finish(bot, server)

    spoken, loads, language = asyncio.run(scenario())
    assert loads == [["en", "pl"]]             # only the load at start
    assert language == "pl"
    assert "pl|reply to odpowiedz po polsku" in spoken


def test_guard_discards_incomplete_input(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[JsonObject], list[str]]:
        bot, server, spoken = await make(tmp_path, guard__enabled=True)
        try:
            bot.fake_transcriber.raw_text = "delete the branch"
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            bot.fake_transcriber.raw_text = "delete the branch, do it."
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            return server.commands, spoken
        finally:
            await finish(bot, server)

    commands, spoken = asyncio.run(scenario())
    assert said(spoken, "The input was incomplete. Say it again.")
    assert [c["text"] for c in commands] == ["delete the branch"]
    assert spoken.count("<sent>") == 1         # no sound 3 for discarded input


def test_empty_transcription_sends_nothing(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[JsonObject], list[str]]:
        bot, server, spoken = await make(tmp_path)
        try:
            bot.fake_transcriber.raw_text = "  "
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            return server.commands, spoken
        finally:
            await finish(bot, server)

    commands, spoken = asyncio.run(scenario())
    assert "en|I did not get a command." in spoken and commands == []


def test_restart_keys_keep_the_start_value(tmp_path: Path) -> None:
    """a menu change of a restart key does not change the running bot."""
    async def scenario() -> tuple[JsonValue, JsonValue, JsonValue]:
        bot, server, spoken = await make(tmp_path)
        try:
            bot.conf.set("segmenter.silence_timeout_ms", 3000, save=False)
            bot.conf.set("guard.enabled", True, save=False)
            return (bot.values.get("segmenter.silence_timeout_ms"), bot.values.get("guard.enabled"),
                    bot.conf.get("segmenter.silence_timeout_ms"))
        finally:
            await finish(bot, server)

    assert asyncio.run(scenario()) == (2500, True, 3000)


def test_typed_command_waits_with_an_hourglass_while_the_agent_is_busy(tmp_path: Path) -> None:
    """a typed command waits in the queue while the agent works, then goes out."""
    async def scenario() -> tuple[list[JsonObject], list[tuple[str, str, str]], list[str], list[str]]:
        bot, server, spoken = await make(tmp_path)
        try:
            reactions: list[tuple[str, str, str]] = []

            def message(text: str, user: int = 7, channel: int = TEXT_CHANNEL) -> SimpleNamespace:
                async def add_reaction(emoji: str) -> None:
                    reactions.append((text, "+", emoji))

                async def remove_reaction(emoji: str, member: object) -> None:
                    reactions.append((text, "-", emoji))
                return SimpleNamespace(id=hash(text), author=SimpleNamespace(bot=False, id=user),
                                       add_reaction=add_reaction, remove_reaction=remove_reaction,
                                       channel=SimpleNamespace(id=channel), content=text)

            await bot._on_message(message("run the tests", user=99))       # not allowed
            await bot._on_message(message("in the voice chat", channel=VOICE_CHANNEL))   # ignored
            await bot._on_message(message("run the tests"))
            await bot.server.wait_state(lambda s: s == SessionState.WORKING, 5)
            await bot._on_message(message("while working"))               # waits in the queue
            await wait_listening(bot)
            return server.commands, reactions, bot.posted, spoken
        finally:
            await finish(bot, server)

    commands, reactions, posted, spoken = asyncio.run(scenario())
    assert [(c["text"], c["mode"]) for c in commands][-1] == ("while working", "text")
    assert {c["text"] for c in commands} == {"run the tests", "while working"}
    thumbs, hourglass = "\N{THUMBS UP SIGN}", bot_module.HOURGLASS
    assert reactions == [("run the tests", "+", thumbs), ("while working", "+", hourglass),
                         ("while working", "-", hourglass), ("while working", "+", thumbs)] or \
        reactions == [("while working", "+", hourglass), ("run the tests", "+", thumbs),
                      ("while working", "-", hourglass), ("while working", "+", thumbs)]
    assert posted == ["reply to run the tests", "reply to while working"]   # also without a voice connection
    assert "<sent>" not in spoken                      # sound 3 is only for speech
    assert not any("busy" in s.lower() for s in spoken if isinstance(s, str))   # no spoken notice in the queue


def test_no_reaction_when_the_server_refuses_and_long_replies_are_split(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[str], list[str], list[str]]:
        bot, server, spoken = await make(tmp_path)
        try:
            reactions: list[str] = []

            async def add_reaction(emoji: str) -> None:
                reactions.append(emoji)

            async def refuse(text: str, mode: str, on_wait: Callable[[str], None] | None = None,
                             on_queued: Callable[[bool], None] | None = None) -> str:
                if on_wait is not None:
                    on_wait("busy")
                raise DeliveryFailed("busy")

            setattr(bot.server, "send_command", refuse)
            await bot._on_message(SimpleNamespace(author=SimpleNamespace(bot=False, id=7), add_reaction=add_reaction,
                                                  channel=SimpleNamespace(id=TEXT_CHANNEL), content="status"))
            await wait_listening(bot)
            await bot._post_reply(ReplyEvent("claude", "s", "c1", "\n".join(["x" * 900] * 5), "en"))
            await bot._post_reply(ReplyEvent("claude", "s", "c2", "", "en"))
            return reactions, bot.posted, spoken
        finally:
            await finish(bot, server)

    reactions, posted, spoken = asyncio.run(scenario())
    assert reactions == [] and said(spoken, "The agent is busy. Please wait, retrying.")
    assert said(spoken, "The agent is busy. Command delivery failed.")
    assert [len(p) for p in posted[:3]] == [1801, 1801, 900]
    assert posted[3] == "The agent gave no answer."


def test_server_not_reachable_is_spoken_once(tmp_path: Path) -> None:
    async def scenario() -> list[str]:
        bot, server, spoken = await make(tmp_path)
        try:
            await server.stop()
            await asyncio.sleep(0.3)
            await bot._server_connection(False)
            await asyncio.sleep(0.2)
            return spoken
        finally:
            await finish(bot, server)

    spoken = asyncio.run(scenario())
    assert spoken.count("en|Server not reachable.") == 1


def test_audio_conversion_and_sounds() -> None:
    import numpy as np

    from gustaw_voice_code_voice_client import audio, sounds

    t = np.arange(48000) / 48000
    tone = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
    stereo = np.repeat(tone, 2).tobytes()
    mixer = audio.Downmixer()
    out = b"".join(mixer.feed(stereo[i:i + 3840]) for i in range(0, len(stereo), 3840)) + mixer.flush()
    assert abs(len(out) // 2 - 16000) < 100
    pcm = audio.to_discord(np.zeros(22050, dtype=np.float32), 22050)
    assert len(pcm) % 3840 == 0 and len(pcm) >= 48000 * 4
    assert len({sounds.listen_sound(), sounds.work_sound(), sounds.sent_sound()}) == 3
    assert len(sounds.sent_sound()) % 3840 == 0
    assert len(sounds.listen_sound()) % 3840 == 0


class FakeVoiceChannel:
    def __init__(self, users: list[int], bots: Sequence[int] = ()) -> None:
        self.id = VOICE_CHANNEL
        self.name = "voice-code"
        self.voice_states = {u: object() for u in [*users, *bots]}
        bot_ids = set(bots)
        self.guild = SimpleNamespace(get_member=lambda uid: SimpleNamespace(bot=uid in bot_ids))


def test_voice_presence_joins_for_allowed_users_and_leaves_when_empty(tmp_path: Path) -> None:
    async def scenario() -> list[str]:
        bot, server, spoken = await make(tmp_path)
        actions: list[str] = []

        class FakeVc:
            def is_connected(self) -> bool:
                return True

        async def join(channel: FakeVoiceChannel) -> bool:
            actions.append("join")
            bot._vc = FakeVc()
            return True

        async def leave(reason: str) -> None:
            actions.append("leave")
            bot._vc = None

        setattr(bot, "_join_voice", join)
        setattr(bot, "_leave_voice", leave)
        bot.bot = SimpleNamespace(user=SimpleNamespace(id=999))
        try:
            await bot._voice_presence(FakeVoiceChannel([], bots=[999]))        # nobody: stay out
            await bot._voice_presence(FakeVoiceChannel([8]))                  # user not allowed: stay out
            await bot._voice_presence(FakeVoiceChannel([7]))                  # allowed user: join
            await bot._voice_presence(FakeVoiceChannel([7, 8], bots=[999]))   # still users: stay
            await bot._voice_presence(FakeVoiceChannel([8], bots=[999]))      # a user is left: stay
            await bot._voice_presence(FakeVoiceChannel([], bots=[999, 5]))    # only bots: leave
            bot.conf.set("discord.allowed_user_ids", ["*"], save=False)
            await bot._voice_presence(FakeVoiceChannel([8]))                  # wildcard: join
            return actions
        finally:
            await finish(bot, server)

    assert asyncio.run(scenario()) == ["join", "leave", "join"]



def test_restart_sends_the_reply_then_ends_with_exit_code_3(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[tuple[str, str | None]], int]:
        bot, server, spoken = await make(tmp_path)
        bot.conf.set("discord.command_channel_id", 333, save=False)
        events: list[tuple[str, str | None]] = []

        async def send(text: str, **kwargs: object) -> None:
            events.append(("sent", text.splitlines()[0]))

        async def close() -> None:
            events.append(("closed", None))

        async def start(token: str) -> None:
            await asyncio.sleep(0)
            raise RuntimeError("Session is closed")

        bot.bot = SimpleNamespace(close=close, start=start, user=None)
        msg = SimpleNamespace(author=SimpleNamespace(bot=False, id=7), channel=SimpleNamespace(id=333, send=send),
                              content="5")
        try:
            await bot._on_message(msg)
            code = await bot.run()
            return events, code
        finally:
            await server.stop()

    events, code = asyncio.run(scenario())
    assert events == [("sent", "The bot restarts."), ("closed", None)]
    assert code == 3


def test_log_lines_go_to_the_log_channel_only(tmp_path: Path) -> None:
    async def scenario() -> dict[int, list[str]]:
        bot, server, spoken = await make(tmp_path, discord__log_channel_id=444)
        sent: dict[int, list[str]] = {444: [], VOICE_CHANNEL: [], TEXT_CHANNEL: []}

        def channel(cid: int) -> SimpleNamespace:
            async def send(text: str, **kwargs: object) -> None:
                sent[cid].append(text)
            return SimpleNamespace(id=cid, send=send, voice_states={}, name=str(cid),
                                   guild=SimpleNamespace(get_member=lambda uid: None))

        channels = {444: channel(444), VOICE_CHANNEL: channel(VOICE_CHANNEL), TEXT_CHANNEL: channel(TEXT_CHANNEL)}
        bot.bot = SimpleNamespace(user="Voice Code#1", guilds=[], get_channel=channels.get)

        async def no_start() -> None:
            return None

        setattr(bot.server, "start", no_start)
        logs.add_handler(bot.channel_log, by_level=True)
        try:
            await bot._on_ready()
            logs.get("watchdog").info("a line for the log channel")
            await bot.channel_log.flush_once()
            return sent
        finally:
            logs.remove_handler(bot.channel_log)
            await bot.channel_log.close_async()
            await finish(bot, server)

    sent = asyncio.run(scenario())
    assert sent[VOICE_CHANNEL] == [] and sent[TEXT_CHANNEL] == []
    assert any("a line for the log channel" in m for m in sent[444])


class _Collector(logging.Handler):
    def __init__(self, records: list[logging.LogRecord]) -> None:
        super().__init__()
        self.records = records

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _segmenter_records(frames: list[bytes], min_ms: int) -> list[logging.LogRecord]:
    from gustaw_voice_code_voice_client.segmenter import Segmenter

    records: list[logging.LogRecord] = []
    handler = _Collector(records)
    logger = logging.getLogger("voice_code.segmenter")
    old = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        seg = Segmenter(lambda f: f[0] == 1, silence_timeout_ms=200, post_speech_ms=150,
                        min_utterance_ms=min_ms, max_utterance_ms=90000)
        t = 0.0
        for frame in frames:
            seg.feed(frame, t)
            t += 0.032
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)
    return records


def test_noise_and_end_of_utterance_are_debug() -> None:
    speech, silence = b"\x01" * 1024, b"\x00" * 1024
    noise = _segmenter_records([speech] * 5 + [silence] * 20, 500)
    ends = _segmenter_records([speech] * 20 + [silence] * 20, 100)
    assert any("Noise discarded" in r.getMessage() for r in noise)
    assert any("End of utterance" in r.getMessage() for r in ends)
    assert all(r.levelno == logging.DEBUG for r in noise + ends)


def test_server_log_lines_go_to_the_log_channel_only(tmp_path: Path) -> None:
    """ERROR lines are status cues; no line goes to the bot log file."""
    async def scenario() -> tuple[list[str], JsonObject | None, JsonObject | None, list[logging.LogRecord]]:
        bot, server, spoken = await make(tmp_path)
        records: list[logging.LogRecord] = []
        handler = _Collector(records)
        root = logging.getLogger(logs.ROOT)
        root.addHandler(handler)
        try:
            await bot._server_event(LogEvent("claude", "watchdog", LogLevel.WARNING, "t", "slow"))
            status_after_warning = bot.feedback.latest_status
            await bot._server_event(LogEvent("claude", "api", LogLevel.ERROR, "t", "it failed"))
            lines = [entry.text for entry in bot.channel_log._entries]
            return lines, status_after_warning, bot.feedback.latest_status, records
        finally:
            root.removeHandler(handler)
            await finish(bot, server)

    lines, after_warning, after_error, records = asyncio.run(scenario())
    assert [line.split(" claude ")[-1] for line in lines] == ["watchdog: slow", "api: it failed"]
    assert after_warning is None
    assert after_error == {"kind": "error", "text": "it failed"}
    assert not any(r.name == "voice_code.server" for r in records)


def test_no_connection_notice_while_a_command_is_in_delivery(tmp_path: Path) -> None:
    """the command in delivery speaks the reason; the one-time notice does not play."""
    async def scenario() -> tuple[list[str], list[str]]:
        bot, server, spoken = await make(tmp_path)
        try:
            bot._delivering = 1
            await bot._server_connection(False)
            await asyncio.sleep(0.1)
            during = list(spoken)
            bot._delivering = 0
            await bot._server_connection(True)
            await bot._server_connection(False)
            await asyncio.sleep(0.1)
            return during, spoken
        finally:
            await finish(bot, server)

    during, spoken = asyncio.run(scenario())
    assert "en|Server not reachable." not in during
    assert spoken.count("en|Server not reachable.") == 1
