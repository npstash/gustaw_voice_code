"""The flow of the bot without Discord and without models: fakes for the models, the fake server.

CI does not run these tests (DESIGN.md, section 9.4). They need the audio requirements.
Run them with: run.sh test -m voice
"""
import asyncio
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.voice
pytest.importorskip("discord")
pytest.importorskip("webrtcvad")
pytest.importorskip("soxr")

from discord_voice_code import bot as bot_module, settings  # noqa: E402
from discord_voice_code.segmenter import Utterance  # noqa: E402
from voice_code_common import logs  # noqa: E402
from voice_code_common.vault import FakeSecrets  # noqa: E402

from fake_server import PASSWORD, USER, FakeServer  # noqa: E402

VOICE_CHANNEL = 222
TEXT_CHANNEL = 555


class FakeVoices:
    def __init__(self):
        self.loaded = set()
        self.loads = []

    def load(self, paths):
        self.loaded = set(paths)
        self.loads.append(sorted(paths))

    def languages(self):
        return set(self.loaded)

    def speak(self, text, language):
        return f"{language}|{text}".encode()


def script(command_id, text, mode):
    language = "pl" if "polsku" in text else "en"
    return [("status", {"kind": "activity", "text": "editing a.py"}),
            ("reply", {"command_id": command_id, "message": f"reply to {text}", "language": language})]


async def make(tmp_path, **changes):
    logs.setup({}, None, settings.COMPONENTS)
    server = FakeServer(tmp_path, script)
    await server.start()
    path = tmp_path / "config.yaml"
    path.write_text(settings.CONFIG_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    conf = settings.load(path)
    conf.set("server.url", server.url)
    conf.set("server.ca_file", server.cert.as_posix())
    conf.set("discord.voice_channel_id", VOICE_CHANNEL)
    conf.set("discord.text_channel_id", TEXT_CHANNEL)
    conf.set("discord.allowed_user_ids", ["7"])
    conf.set("repair.enabled", True)    # the tests cover repair; the committed file can have it off
    for key, value in changes.items():
        conf.set(key.replace("__", "."), value)
    bot = bot_module.VoiceBot(conf, FakeSecrets({"server_user": USER, "server_password": PASSWORD,
                                                 "discord_bot_token": "x"}))
    spoken = []
    from discord_voice_code import sounds
    names = {sounds.listen_sound(): "<listen>", sounds.work_sound(): "<work>", sounds.sent_sound(): "<sent>"}

    async def play(pcm):
        spoken.append(pcm.decode() if pcm[:3] in (b"en|", b"pl|") else names[pcm])
        await asyncio.sleep(0.005)

    bot.feedback._play = play
    bot.posted = []        # the text that the bot writes into the text channel

    async def post(text, **kwargs):
        bot.posted.append(text)

    chat = SimpleNamespace(id=TEXT_CHANNEL, send=post)
    bot.bot = SimpleNamespace(user=SimpleNamespace(id=999), guilds=[], get_channel={TEXT_CHANNEL: chat}.get)
    bot.voices = FakeVoices()
    bot.plan.first_path = lambda name, suffix="": tmp_path / f"{name}{suffix}"
    bot.raw_text = "git pusch the brunch"
    bot.transcriber = SimpleNamespace(transcribe=lambda audio, model, lang: bot.raw_text)
    bot.repaired = "git push the branch"
    bot.repairer = SimpleNamespace(repair=lambda messages, path: bot.repaired)
    await bot._load_language("en")
    await bot.server.start()
    await bot.server.wait_connected(5)
    bot._tasks.append(asyncio.get_running_loop().create_task(bot._pipeline()))
    return bot, server, spoken


async def finish(bot, server):
    for task in bot._tasks:
        task.cancel()
    await bot.server.close()
    await server.stop()


async def wait_listening(bot, timeout=5.0):
    for _ in range(int(timeout / 0.01)):
        if bot.state == bot_module.LISTENING and bot._jobs.empty() and not bot._pipeline_busy:
            await asyncio.sleep(0.05)
            if bot.state == bot_module.LISTENING:
                return
        await asyncio.sleep(0.01)
    raise AssertionError(f"state {bot.state}")


def test_spoken_command_is_repaired_sent_and_the_reply_spoken(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        try:
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            assert bot.state == bot_module.WORKING
            await wait_listening(bot)
            return server.commands, spoken, bot.turns.recent(), bot.posted
        finally:
            await finish(bot, server)

    commands, spoken, turns, posted = asyncio.run(scenario())
    assert [(c["text"], c["mode"]) for c in commands] == [("git push the branch", "voice")]
    assert "en|reply to git push the branch" in spoken
    assert spoken[0] == "<work>" and spoken[-1] == "<listen>"      # sound 2 first, sound 1 last
    assert spoken.count("<sent>") == 1 and spoken.index("<sent>") > 0   # sound 3 after the send
    assert posted == ["reply to git push the branch"]
    assert [(t.command, t.reply) for t in turns] == [("git push the branch", "reply to git push the branch")]


def test_reply_in_another_language_loads_its_models(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        try:
            bot.repaired = "odpowiedz po polsku"
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            return spoken, bot.voices.loads, bot.language
        finally:
            await finish(bot, server)

    spoken, loads, language = asyncio.run(scenario())
    assert loads == [["en"], ["pl"]]
    assert language == "pl"
    assert "pl|reply to odpowiedz po polsku" in spoken


def test_guard_discards_incomplete_input(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path, guard__enabled=True)
        try:
            bot.raw_text = "delete the branch"
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            bot.raw_text = "delete the branch, do it."
            bot.repairer = SimpleNamespace(repair=lambda messages, path: messages[1]["content"].splitlines()[-1])
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            return server.commands, spoken
        finally:
            await finish(bot, server)

    commands, spoken = asyncio.run(scenario())
    assert "en|The input was incomplete. Say it again." in spoken
    assert [c["text"] for c in commands] == ["delete the branch"]
    assert spoken.count("<sent>") == 1         # no sound 3 for discarded input


def test_empty_repair_and_repair_off(tmp_path):
    async def scenario(repair: bool):
        # repair.enabled applies only after a restart (DESIGN.md, section 8.5): one bot for each value.
        folder = tmp_path / str(repair)
        folder.mkdir()
        bot, server, spoken = await make(folder, repair__enabled=repair)
        try:
            bot.repaired = "-"
            if not repair:
                bot.repairer = None
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            return server.commands, spoken
        finally:
            await finish(bot, server)

    commands, spoken = asyncio.run(scenario(True))
    assert "en|I did not get a command." in spoken and commands == []
    commands, spoken = asyncio.run(scenario(False))
    assert [c["text"] for c in commands] == ["git pusch the brunch"]


def test_restart_keys_keep_the_start_value(tmp_path):
    """DESIGN.md, section 8.5: a menu change of a restart key does not change the running bot."""
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        try:
            bot.conf.set("repair.enabled", False, save=False)
            bot.conf.set("guard.enabled", True, save=False)
            return bot.get("repair.enabled"), bot.get("guard.enabled"), bot.conf.get("repair.enabled")
        finally:
            await finish(bot, server)

    assert asyncio.run(scenario()) == (True, True, False)


def test_typed_command_waits_with_an_hourglass_while_claude_is_busy(tmp_path):
    """SRS.md, REQ-045: a typed command waits in the queue while Claude works, then goes out."""
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        try:
            reactions = []

            def message(text, user=7, channel=TEXT_CHANNEL):
                async def add_reaction(emoji):
                    reactions.append((text, "+", emoji))

                async def remove_reaction(emoji, member):
                    reactions.append((text, "-", emoji))
                return SimpleNamespace(id=hash(text), author=SimpleNamespace(bot=False, id=user),
                                       add_reaction=add_reaction, remove_reaction=remove_reaction,
                                       channel=SimpleNamespace(id=channel), content=text)

            await bot._on_message(message("run the tests", user=99))       # not allowed
            await bot._on_message(message("in the voice chat", channel=VOICE_CHANNEL))   # ignored
            await bot._on_message(message("run the tests"))
            await bot.server.wait_state(lambda s: s == "working", 5)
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


def test_no_reaction_when_the_server_refuses_and_long_replies_are_split(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        try:
            reactions = []

            async def add_reaction(emoji):
                reactions.append(emoji)

            async def refuse(text, mode, on_wait=None, on_queued=None):
                on_wait("busy")
                raise bot_module.DeliveryFailed("busy")

            bot.server.send_command = refuse
            await bot._on_message(SimpleNamespace(author=SimpleNamespace(bot=False, id=7), add_reaction=add_reaction,
                                                  channel=SimpleNamespace(id=TEXT_CHANNEL), content="status"))
            await wait_listening(bot)
            await bot._post_reply({"command_id": "c1", "message": "\n".join(["x" * 900] * 5), "language": "en"})
            await bot._post_reply({"command_id": "c2", "message": "", "language": "en"})
            return reactions, bot.posted, spoken
        finally:
            await finish(bot, server)

    reactions, posted, spoken = asyncio.run(scenario())
    assert reactions == [] and "en|Claude is busy. Please wait, retrying." in spoken
    assert "en|Claude is busy. Command delivery failed." in spoken
    assert [len(p) for p in posted[:3]] == [1801, 1801, 900]
    assert posted[3] == "Claude gave no answer."


def test_server_not_reachable_is_spoken_once(tmp_path):
    async def scenario():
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


def test_audio_conversion_and_sounds():
    import numpy as np

    from discord_voice_code import audio, sounds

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
    def __init__(self, users, bots=()):
        self.id = VOICE_CHANNEL
        self.name = "voice-code"
        self.voice_states = {u: object() for u in [*users, *bots]}
        bot_ids = set(bots)
        self.guild = SimpleNamespace(get_member=lambda uid: SimpleNamespace(bot=uid in bot_ids))


def test_voice_presence_joins_for_allowed_users_and_leaves_when_empty(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        actions = []

        class FakeVc:
            def is_connected(self):
                return True

        async def join(channel):
            actions.append("join")
            bot._vc = FakeVc()
            return True

        async def leave(reason):
            actions.append("leave")
            bot._vc = None

        bot._join_voice, bot._leave_voice = join, leave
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



def test_restart_sends_the_reply_then_ends_with_exit_code_3(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        bot.conf.set("discord.command_channel_id", 333, save=False)
        events = []

        async def send(text, **kwargs):
            events.append(("sent", text.splitlines()[0]))

        async def close():
            events.append(("closed", None))

        async def start(token):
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


def test_log_lines_go_to_the_log_channel_only(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path, discord__log_channel_id=444)
        sent = {444: [], VOICE_CHANNEL: [], TEXT_CHANNEL: []}

        def channel(cid):
            async def send(text, **kwargs):
                sent[cid].append(text)
            return SimpleNamespace(id=cid, send=send, voice_states={}, name=str(cid),
                                   guild=SimpleNamespace(get_member=lambda uid: None))

        channels = {444: channel(444), VOICE_CHANNEL: channel(VOICE_CHANNEL), TEXT_CHANNEL: channel(TEXT_CHANNEL)}
        bot.bot = SimpleNamespace(user="Voice Code#1", guilds=[], get_channel=channels.get)

        async def no_start():
            return None

        bot.server.start = no_start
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


def _segmenter_records(frames, min_ms):
    import logging

    from discord_voice_code.segmenter import Segmenter

    records = []
    handler = logging.Handler()
    handler.emit = records.append
    logger = logging.getLogger("voice_code.segmenter")
    old = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        seg = Segmenter(lambda f: f[0] == 1, frame_ms=20, packet_gap_ms=2000, silence_timeout_ms=200,
                        min_utterance_ms=min_ms, max_utterance_ms=90000)
        for frame in frames:
            seg.feed(frame, 0.0)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)
    return records


def test_noise_and_end_of_utterance_are_debug():
    import logging

    speech, silence = b"\x01" * 640, b"\x00" * 640
    noise = _segmenter_records([speech] * 5 + [silence] * 20, 500)
    ends = _segmenter_records([speech] * 20 + [silence] * 20, 100)
    assert any("Noise discarded" in r.getMessage() for r in noise)
    assert any("End of utterance" in r.getMessage() for r in ends)
    assert all(r.levelno == logging.DEBUG for r in noise + ends)


def test_server_log_lines_go_to_the_log_channel_only(tmp_path):
    """SRS.md, REQ-037 and REQ-087: ERROR lines are status cues; no line goes to the bot log file."""
    import logging

    async def scenario():
        bot, server, spoken = await make(tmp_path)
        records = []
        handler = logging.Handler()
        handler.emit = records.append
        root = logging.getLogger(logs.ROOT)
        root.addHandler(handler)
        try:
            await bot._server_event("log", {"component": "watchdog", "level": "WARNING",
                                            "time": "t", "message": "slow"})
            status_after_warning = bot.feedback.latest_status
            await bot._server_event("log", {"component": "api", "level": "ERROR",
                                            "time": "t", "message": "it failed"})
            lines = [entry.text for entry in bot.channel_log._entries]
            return lines, status_after_warning, bot.feedback.latest_status, records
        finally:
            root.removeHandler(handler)
            await finish(bot, server)

    lines, after_warning, after_error, records = asyncio.run(scenario())
    assert [line.split(" server ")[-1] for line in lines] == ["watchdog: slow", "api: it failed"]
    assert after_warning is None
    assert after_error == {"kind": "error", "text": "it failed"}
    assert not any(r.name == "voice_code.server" for r in records)


def test_no_connection_notice_while_a_command_is_in_delivery(tmp_path):
    """SRS.md, REQ-042: the command in delivery speaks the reason; the one-time notice does not play."""
    async def scenario():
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
