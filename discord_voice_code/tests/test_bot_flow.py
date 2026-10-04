"""The flow of the bot without Discord and without models: fakes for the models, the fake server.

CI does not run these tests (DESIGN.md, section 12.7). They need the audio requirements.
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
    conf.set("discord.allowed_user_ids", ["7"])
    for key, value in changes.items():
        conf.set(key.replace("__", "."), value)
    bot = bot_module.VoiceBot(conf, FakeSecrets({"server_user": USER, "server_password": PASSWORD,
                                                 "discord_bot_token": "x"}))
    spoken = []

    async def play(pcm):
        spoken.append(pcm.decode() if pcm[:3] in (b"en|", b"pl|") else "<sound>")
        await asyncio.sleep(0.005)

    bot.feedback._play = play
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
            return server.commands, spoken, bot.turns.recent()
        finally:
            await finish(bot, server)

    commands, spoken, turns = asyncio.run(scenario())
    assert [(c["text"], c["mode"]) for c in commands] == [("git push the branch", "voice")]
    assert "en|reply to git push the branch" in spoken
    assert spoken[0] == "<sound>" and spoken[-1] == "<sound>"      # sound 2 first, sound 1 last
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


def test_empty_repair_and_repair_off(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        try:
            bot.repaired = "-"
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            bot.conf.set("repair.enabled", False, save=False)
            bot.repairer = None
            bot._utterance(7, Utterance(b"\x00" * 32000, 1000, "pause"))
            await wait_listening(bot)
            return server.commands, spoken
        finally:
            await finish(bot, server)

    commands, spoken = asyncio.run(scenario())
    assert "en|I did not get a command." in spoken
    assert [c["text"] for c in commands] == ["git pusch the brunch"]


def test_typed_command_only_when_listening(tmp_path):
    async def scenario():
        bot, server, spoken = await make(tmp_path)
        try:
            def message(text, user=7):
                return SimpleNamespace(author=SimpleNamespace(bot=False, id=user),
                                       channel=SimpleNamespace(id=VOICE_CHANNEL), content=text)

            await bot._on_message(message("run the tests", user=99))       # not allowed
            await bot._on_message(message("run the tests"))
            await bot._on_message(message("while working"))               # not Listening: discarded
            await wait_listening(bot)
            return server.commands
        finally:
            await finish(bot, server)

    commands = asyncio.run(scenario())
    assert [(c["text"], c["mode"]) for c in commands] == [("run the tests", "voice")]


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
    assert sounds.listen_sound() != sounds.work_sound()
    assert len(sounds.listen_sound()) % 3840 == 0
