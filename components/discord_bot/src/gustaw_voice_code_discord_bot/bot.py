"""The Discord bot: the audio layer and the maintenance channels.

The bot has three states: Listening, Working and Speaking.
It records speech only in the Listening state.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from gustaw_voice_code_voice_client import config as cfg
from gustaw_agent_broker_client import LogEvent, NoticeEvent, ReplyEvent, SessionState, StateEvent, StatusEvent
from gustaw_voice_code_voice_client import gitinfo, logs, tls, vault

from gustaw_voice_code_voice_client import downloader, guard, settings, sounds
from gustaw_voice_code_voice_client.engines import PiperVoices, SileroVad, Transcriber, VoiceSynthesizer, WhisperTranscriber
from gustaw_voice_code_voice_client.plan import LANGUAGES, ModelPlan
from gustaw_voice_code_voice_client.feedback import Feedback, message
from .logchannel import ChannelLogHandler, pack
from .menus import CommandChannel
from gustaw_voice_code_voice_client.segmenter import FRAME_BYTES, Segmenter, Utterance
from gustaw_voice_code_voice_client.agent_client import AgentClient, DeliveryFailed, Event

if TYPE_CHECKING:   # the audio and Discord libraries load when the bot starts
    from discord import Member, Message, VoiceChannel, VoiceClient, VoiceState

    from gustaw_voice_code_voice_client.audio import Downmixer
    from gustaw_voice_code_voice_client.engines import VadStream

log_watchdog = logs.get("watchdog")
log_capture = logs.get("voice_capture")
log_transcription = logs.get("transcription")
log_feedback = logs.get("feedback")
log_server = logs.get("server_client")

LISTENING, WORKING, SPEAKING = "Listening", "Working", "Speaking"
END_NOTICES = ("command_failed", "command_dropped", "lifecycle")
RESTART = 3
HOURGLASS = "\N{HOURGLASS WITH FLOWING SAND}"


@dataclass
class Job:
    user_id: int
    utterance: Utterance | None = None
    text: str | None = None          # a typed command
    message: Message | None = None   # the Discord message of a typed command


class VoiceBot:
    def __init__(self, conf: cfg.ConfigFile, secrets: vault.Secrets, files: dict[str, str] | None = None):
        import discord

        from gustaw_voice_code_voice_client.audio import Downmixer

        self.discord = discord
        self.Downmixer = Downmixer
        self.conf = conf
        # The keys that apply only after Restart bot keep their start values.
        self.values = cfg.StartValues(conf, settings.applies_at_restart)
        self.get = self.values.get
        self.secrets = secrets
        self.plan = ModelPlan(self.get, settings.MODELS_DIR)
        self.language = self.values.get_str("language.default")
        accurate, fast = self.plan.whisper_names()
        self.transcriber: Transcriber = WhisperTranscriber(
            self.plan.folder(accurate), self.plan.folder(fast), self.values.get_str("transcription.device"),
            self.values.get_float("transcription.switch_s"), self.values.get_str("transcription.vocabulary_prompt"),
            settings.OV_CACHE_DIR)
        self.voices: VoiceSynthesizer = PiperVoices()
        self.vad = SileroVad(self.plan.file(self.plan.vad_name(), ".onnx"), self.values.get_float("segmenter.vad_threshold"))
        self.started = time.monotonic()
        self.commit = gitinfo.git_commit(settings.PROJECT)
        self.exit_code = 0
        self._restart_pending = False

        self.server = AgentClient.http(
            self.values.get_str("server.url"), secrets.get("broker_username"), secrets.get("broker_password"),
            self.values.get_str("server.client_id"), settings.ca_file(self.values.get_str("server.ca_file")),
            settings.STATE_FILE, self.values.get_str("agents.default"),
            lambda: settings.agent_settings(self.values.get_str, self.values.get),
            reconnect_s=self.values.get_float("server.reconnect_s"),
            on_event=self._server_event, on_connection=self._server_connection)
        self.feedback = Feedback(self._play, self._synthesize,
                                 lambda: self.values.get_float("feedback.narration_interval_s"),
                                 lambda: self.values.get_float("feedback.status_cooldown_s"))
        self.feedback.language = self.language
        self.channel_log = ChannelLogHandler()
        self.menu = CommandChannel(conf, self.server, settings.COMPONENTS, self._bot_status, self.restart,
                                   settings.applies_at_restart, settings.check_models)

        self._segmenters: dict[int, Segmenter] = {}
        self._downmixers: dict[int, Downmixer] = {}
        self._work_vad: dict[int, VadStream] = {}       # speech while the agent works: one VAD stream for each speaker
        self._work_audio: dict[int, bytes] = {}
        self._jobs: asyncio.Queue[Job] = asyncio.Queue()
        self._pipeline_busy = False
        self._speaking = 0
        self._server_working = False
        self.state = LISTENING
        self._current: tuple[str, str] | None = None     # (command ID, text)
        self._command_done: asyncio.Event = asyncio.Event()
        self._unreachable_spoken = False
        self._delivering = 0                 # commands in delivery
        self._hourglass: set[int] = set()    # the IDs of the typed messages that show the hourglass
        self._reaction_lock = asyncio.Lock()
        self._vc: VoiceClient | None = None
        self._voice_lock = asyncio.Lock()
        self._tasks: list[asyncio.Task[None]] = []
        self._ready = False

        intents = discord.Intents.default()
        intents.message_content = True
        intents.voice_states = True
        import aiohttp

        # Discord REST and both gateways use this connector: the certificate check of the OS.
        self.bot = discord.Bot(intents=intents,
                               connector=aiohttp.TCPConnector(ssl=tls.public_context()))
        self.bot.add_listener(self._on_ready, "on_ready")
        self.bot.add_listener(self._on_message, "on_message")
        self.bot.add_listener(self._on_voice_state_update, "on_voice_state_update")

    # --- state -------------------------------------------------------------------------

    def _update_state(self) -> None:
        if self._speaking:
            new = SPEAKING
        elif self._pipeline_busy or self._server_working:
            new = WORKING
        else:
            new = LISTENING
        if new == self.state:
            return
        old, self.state = self.state, new
        log_feedback.debug("State %s -> %s", old, new)
        if new == LISTENING:
            for segmenter in self._segmenters.values():
                segmenter.reset()
            asyncio.get_running_loop().create_task(self._listen_sound())

    async def _listen_sound(self) -> None:
        await self.feedback.sound(sounds.listen_sound())

    def restart(self) -> None:
        """Restart bot: end with exit code 3. The launcher starts the bot again.

        The bot closes only after it sent the reply of the command channel (_on_message).
        """
        self.exit_code = RESTART
        self._restart_pending = True

    async def _close_for_restart(self) -> None:
        log_watchdog.info("Restart of the bot")
        await self.channel_log.flush_once()
        await self.bot.close()

    # --- audio output ------------------------------------------------------------------

    async def _play(self, pcm: bytes) -> None:
        vc = self._vc
        if vc is None or not vc.is_connected() or not pcm:
            return
        from .capture import BufferSource

        done = asyncio.get_running_loop().create_future()

        def after(error: Exception | None) -> None:
            if not done.done():
                done.get_loop().call_soon_threadsafe(done.set_result, error)

        while vc.is_playing():
            await asyncio.sleep(0.05)
        vc.play(BufferSource(pcm), after=after)
        error = await done
        if error:
            log_feedback.warning("Playback error: %s", error)

    async def _synthesize(self, text: str, language: str) -> bytes:
        if language not in self.voices.languages():
            language = next(iter(self.voices.languages()), language)
        return await asyncio.to_thread(self.voices.speak, text, language)

    def load_models(self) -> None:
        """Load all models before the bot connects."""
        started = time.monotonic()
        self.transcriber.load()
        self.voices.load({lang: self.plan.file(self.plan.voice_name(lang), ".onnx") for lang in LANGUAGES})
        self.vad.load()
        log_watchdog.info("All models loaded in %.1f s", time.monotonic() - started)

    def _set_language(self, language: str) -> None:
        """The current language: the language of the last reply."""
        self.language = language
        self.feedback.language = language

    # --- audio input -------------------------------------------------------------------

    def _segmenter(self, user_id: int) -> Segmenter:
        if user_id not in self._segmenters:
            stream = self.vad.stream()
            self._segmenters[user_id] = Segmenter(
                stream.is_speech,
                silence_timeout_ms=self.values.get_int("segmenter.silence_timeout_ms"),
                post_speech_ms=self.values.get_int("segmenter.post_speech_ms"),
                min_utterance_ms=self.values.get_int("segmenter.min_utterance_ms"),
                max_utterance_ms=self.values.get_int("segmenter.max_utterance_ms"),
                name=str(user_id), reset_vad=stream.reset)
            self._downmixers[user_id] = self.Downmixer()
            self._work_vad[user_id] = self.vad.stream()
            self._work_audio[user_id] = b""
            log_capture.debug("New speaker %s", user_id)
        return self._segmenters[user_id]

    def on_audio(self, user_id: int, pcm: bytes, now: float) -> None:
        """One packet from Pycord, in the event loop."""
        if not settings.user_allowed(self.values.get_list("discord.allowed_user_ids"), user_id):
            return
        segmenter = self._segmenter(user_id)
        mono = self._downmixers[user_id].feed(pcm)
        if self.state == LISTENING:
            utterance = segmenter.feed(mono, now)
            if utterance is not None:
                self._utterance(user_id, utterance)
        elif self.state == WORKING and self._server_working and not self._pipeline_busy:
            pending = self._work_audio[user_id] + mono
            speech = False
            while len(pending) >= FRAME_BYTES:
                speech = self._work_vad[user_id].is_speech(pending[:FRAME_BYTES]) or speech
                pending = pending[FRAME_BYTES:]
            self._work_audio[user_id] = pending
            if speech:
                asyncio.get_running_loop().create_task(self.feedback.on_demand())

    def _utterance(self, user_id: int, utterance: Utterance) -> None:
        if self.state != LISTENING:
            return
        for segmenter in self._segmenters.values():
            segmenter.reset()
        self._pipeline_busy = True
        self._update_state()
        self._jobs.put_nowait(Job(user_id, utterance=utterance))

    async def _segment_timer(self) -> None:
        while True:
            await asyncio.sleep(0.05)
            if self.state != LISTENING:
                continue
            now = time.monotonic()
            for user_id, segmenter in list(self._segmenters.items()):
                utterance = segmenter.check(now)
                if utterance is not None:
                    self._utterance(user_id, utterance)
                    break

    # --- pipeline ------------------------------------------------------------------------

    async def _pipeline(self) -> None:
        while True:
            job = await self._jobs.get()
            try:
                if job.utterance is not None:
                    await self._voice_job(job)
                elif job.text is not None and await self._send(
                        job.text, self.values.get_str("discord.typed_mode"), job.message):
                    await self._react(job.message)
            except Exception:  # noqa: BLE001 - one failure must not stop the bot
                log_feedback.exception("The command failed in the bot")
                await self.feedback.say(message("error", self.language))
            finally:
                self._pipeline_busy = False
                self._update_state()

    async def _voice_job(self, job: Job) -> None:
        if job.utterance is None:
            return
        await self.feedback.sound(sounds.work_sound())
        raw, detected = await asyncio.to_thread(self.transcriber.transcribe, job.utterance.audio)
        log_transcription.debug("Raw text (%s): %s", detected, raw)
        text = raw
        if self.values.get_bool("guard.enabled"):
            guarded = guard.apply(raw, self.values.get_str("guard.phrase"))
            if guarded is None:
                log_transcription.debug("Discarded, no guard phrase: %s", raw)
                await self.feedback.say_key("incomplete")
                return
            text = guarded
        if not text.strip():
            await self.feedback.say_key("no_command")
            return
        if await self._send(text):
            await self.feedback.sound(sounds.sent_sound())

    async def _react(self, msg: Message | None) -> None:
        """Feedback for a typed command that the server accepted."""
        if msg is None:
            return
        try:
            await msg.add_reaction("\N{THUMBS UP SIGN}")
        except Exception as exc:  # noqa: BLE001 - for example no permission to add reactions
            log_server.warning("The reaction was not added: %s", exc)

    def _delivery_text(self, reason: str, final: bool) -> str:
        """The reason of a delivery failure, then "please wait" or "delivery failed"."""
        return f"{message(reason, self.language)} {message('delivery_failed' if final else 'retrying', self.language)}"

    async def _set_hourglass(self, msg: Message | None, on: bool) -> None:
        """Show or remove the hourglass of a typed command that waits for the busy server."""
        if msg is None:
            return
        key = getattr(msg, "id", None) or id(msg)
        async with self._reaction_lock:
            if (key in self._hourglass) == on:
                return
            try:
                if on:
                    self._hourglass.add(key)
                    await msg.add_reaction(HOURGLASS)
                else:
                    self._hourglass.discard(key)
                    await msg.remove_reaction(HOURGLASS, self.bot.user)
            except Exception as exc:  # noqa: BLE001 - for example no permission to add reactions
                log_server.warning("The hourglass was not changed: %s", exc)

    async def _send(self, text: str, mode: str = "voice", msg: Message | None = None) -> bool:
        """Send a command to the server. Return True if the server accepted it.

        While the command waits, speak the reason every DELIVERY_NOTICE_INTERVAL.
        A typed command (``msg``) waits in a queue with the hourglass while the server is busy.
        """
        def waiting(reason: str) -> None:
            asyncio.get_running_loop().create_task(self.feedback.say(self._delivery_text(reason, False)))

        queued: Callable[[bool], None] | None = None
        if msg is not None:
            def queued(on: bool) -> None:
                asyncio.get_running_loop().create_task(self._set_hourglass(msg, on))

        self._delivering += 1
        try:
            command_id = await self.server.send_command(text, mode, on_wait=waiting, on_queued=queued)
        except DeliveryFailed as exc:
            log_server.error("Command not sent: %s", exc)
            await self._set_hourglass(msg, False)
            await self.feedback.say(self._delivery_text(exc.reason, True))
            return False
        finally:
            self._delivering -= 1
        await self._set_hourglass(msg, False)
        self._current = (command_id, text)
        self._command_done.clear()
        self._server_working = True
        # The pipeline ends here. The server state keeps the bot in Working until the reply.
        return True

    # --- server events -------------------------------------------------------------------

    async def _server_connection(self, connected: bool) -> None:
        if connected:
            log_watchdog.info("Agent %s connected", self.server.agent)
            self._unreachable_spoken = False
            return
        log_watchdog.warning("Agent %s not connected; connect again every %s s", self.server.agent,
                             self.values.get("server.reconnect_s"))
        self._server_working = False
        self.feedback.working(False)
        self._update_state()
        if not self._unreachable_spoken:
            self._unreachable_spoken = True
            # A command in delivery speaks the reason itself.
            if not self._delivering:
                asyncio.get_running_loop().create_task(self.feedback.say_key("unreachable"))

    async def _server_event(self, event: Event) -> None:
        current = event.agent == self.server.agent
        if isinstance(event, StateEvent):
            if current:
                working = event.state == SessionState.WORKING
                self._server_working = working
                self.feedback.working(working)
                self._update_state()
        elif isinstance(event, StatusEvent):
            if current:
                self.feedback.on_status({"kind": event.kind.value, "text": event.text})
        elif isinstance(event, ReplyEvent):
            asyncio.get_running_loop().create_task(self._speak_reply(event))
            asyncio.get_running_loop().create_task(self._post_reply(event))
        elif isinstance(event, LogEvent):
            self._server_log(event)
        elif isinstance(event, NoticeEvent):
            # A notice of the broker stream about another agent is not spoken.
            if current or event.session is not None:
                asyncio.get_running_loop().create_task(self._speak(event.text))
            if self._current and event.command_id == self._current[0] and event.kind in END_NOTICES:
                self._current = None

    def _server_log(self, event: LogEvent) -> None:
        """A log line of an agent: to the log channel only, not to the bot log file.

        The component of the line is the name of the agent. An ERROR line of the current agent is
        also a status for the status cues. Other levels are never spoken.
        """
        level = event.level.value
        record = logging.makeLogRecord({
            "name": "voice_code.server", "levelno": logs.level_number(level),
            "levelname": level, "msg": f"{event.component}: {event.message}"})
        record.component = event.agent
        self.channel_log.emit(record)
        if level == "ERROR" and event.agent == self.server.agent:
            self.feedback.on_status({"kind": "error", "text": event.message})

    async def _speak(self, text: str, language: str | None = None) -> None:
        self._speaking += 1
        self._update_state()
        try:
            await self.feedback.say(text, language)
        finally:
            self._speaking -= 1
            self._update_state()

    async def _speak_reply(self, event: ReplyEvent) -> None:
        self._speaking += 1
        self._update_state()
        try:
            language = event.language
            if language in self.voices.languages():
                self._set_language(language)
            text = event.message or message("empty_reply", language)
            await self.feedback.say(text, language)
            if self._current and event.command_id == self._current[0]:
                self._current = None
        finally:
            self._speaking -= 1
            self._update_state()

    async def _post_reply(self, event: ReplyEvent) -> None:
        """Write the reply into the text channel.

        Do this also when the bot is not in the voice channel.
        """
        text = event.message or message("empty_reply", event.language)
        try:
            channel = await self._channel("discord.text_channel_id")
            if channel is None:
                return
            for part in pack(text.splitlines()):
                await channel.send(part, allowed_mentions=self.discord.AllowedMentions.none())
        except Exception as exc:  # noqa: BLE001 - the log has the reply
            log_server.warning("The reply was not written to the text channel: %s", exc)

    # --- Discord -------------------------------------------------------------------------

    async def _on_ready(self) -> None:
        if self._ready:
            return
        self._ready = True
        log_watchdog.info("Discord connected as %s", self.bot.user)
        guilds = ", ".join(f"{g.name} ({g.id})" for g in self.bot.guilds) or "none"
        log_watchdog.info("Discord servers of the bot: %s", guilds)
        if self.values.get_int("discord.guild_id") not in {g.id for g in self.bot.guilds}:
            log_watchdog.error("The bot is not a member of the server %s. Invite it with the OAuth2 URL "
                               "of the Discord Developer Portal", self.values.get("discord.guild_id"))
        log_channel = await self._channel("discord.log_channel_id")
        if log_channel is not None:
            async def send_log(text: str) -> None:
                await log_channel.send(text, allowed_mentions=self.discord.AllowedMentions.none())
            self.channel_log.attach(send_log)
        else:
            log_watchdog.error("The log channel %s is not available", self.values.get("discord.log_channel_id"))
        if await self._channel("discord.text_channel_id") is None:
            log_watchdog.error("The text channel %s is not available", self.values.get("discord.text_channel_id"))
        await self.server.start()
        loop = asyncio.get_running_loop()
        self._tasks += [loop.create_task(self._pipeline()), loop.create_task(self._segment_timer()),
                        loop.create_task(self._voice_watchdog()), loop.create_task(self._heartbeat())]
        channel = await self._channel("discord.voice_channel_id")
        if channel is None:
            log_watchdog.error("The voice channel %s is not available", self.values.get("discord.voice_channel_id"))
        else:
            await self._voice_presence(channel)

    # --- voice presence: join when an allowed user is in the channel, leave when no user is ---

    def _users_in(self, channel: VoiceChannel) -> list[int]:
        """The IDs of the users (not bots) in the voice channel."""
        users: list[int] = []
        for user_id in channel.voice_states:
            if self.bot.user is not None and user_id == self.bot.user.id:
                continue
            member = channel.guild.get_member(user_id)
            if member is not None and member.bot:
                continue
            users.append(user_id)
        return users

    def _connected(self) -> bool:
        return self._vc is not None and self._vc.is_connected()

    async def _voice_presence(self, channel: VoiceChannel) -> None:
        """Join or leave the voice channel to match the users in it."""
        async with self._voice_lock:
            users = self._users_in(channel)
            allowed = [u for u in users if settings.user_allowed(self.values.get_list("discord.allowed_user_ids"), u)]
            if not self._connected() and allowed:
                await self._join_voice(channel)
            elif self._connected() and not users:
                await self._leave_voice("no user is in the channel")

    async def _on_voice_state_update(self, member: Member, before: VoiceState, after: VoiceState) -> None:
        if member.bot:
            return
        target = self.values.get_int("discord.voice_channel_id")
        changed = {c.id for c in (before.channel, after.channel) if c is not None}
        if target not in changed:
            return
        channel = after.channel if after.channel is not None and after.channel.id == target else before.channel
        log_capture.info("User %s %s the voice channel", member.id,
                         "joined" if after.channel is not None and after.channel.id == target else "left")
        await self._voice_presence(channel)

    async def _join_voice(self, channel: VoiceChannel) -> bool:
        from .capture import ForwardSink

        try:
            if self._vc is not None:
                with contextlib.suppress(Exception):
                    await self._vc.disconnect(force=True)
            vc: VoiceClient = await channel.connect(timeout=30, reconnect=True)
            self._vc = vc
            vc.start_recording(ForwardSink(asyncio.get_running_loop(), self.on_audio))
        except Exception as exc:  # noqa: BLE001
            log_watchdog.warning("Voice join failed: %s", exc)
            return False
        log_capture.info("Voice connected to %s", channel.name)
        self._update_state()
        await self._listen_sound()
        return True

    async def _leave_voice(self, reason: str) -> None:
        vc, self._vc = self._vc, None
        if vc is not None:
            with contextlib.suppress(Exception):
                vc.stop_recording()
            with contextlib.suppress(Exception):
                await vc.disconnect(force=True)
        for segmenter in self._segmenters.values():
            segmenter.reset()
        log_capture.info("Voice left: %s", reason)

    async def _channel(self, key: str) -> VoiceChannel | None:
        """Find a channel of the configuration. Log the reason if the bot cannot use it."""
        channel_id = self.values.get_int(key)
        channel = self.bot.get_channel(channel_id)
        if channel is not None:
            return channel
        try:
            return await self.bot.fetch_channel(channel_id)
        except self.discord.Forbidden:
            log_watchdog.error("%s %s: the bot has no permission to view this channel", key, channel_id)
        except self.discord.NotFound:
            log_watchdog.error("%s %s: no such channel, or the bot is not a member of its server", key, channel_id)
        except self.discord.HTTPException as exc:
            log_watchdog.error("%s %s: Discord error: %s", key, channel_id, exc)
        return None

    async def _voice_watchdog(self) -> None:
        """Join again after a lost connection, if an allowed user is still in the channel."""
        while True:
            await asyncio.sleep(self.values.get_float("watchdog.voice_rejoin_s"))
            channel = self.bot.get_channel(self.values.get_int("discord.voice_channel_id"))
            if channel is None:
                continue
            was_connected = self._connected()
            await self._voice_presence(channel)
            vc = self._vc
            if not was_connected and self._connected():
                log_watchdog.info("Voice joined again")
            elif vc is not None and vc.is_connected() and not vc.is_recording():
                log_watchdog.info("Voice recording stopped; start again")
                from .capture import ForwardSink
                with contextlib.suppress(Exception):
                    vc.start_recording(ForwardSink(asyncio.get_running_loop(), self.on_audio))

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(self.values.get_float("watchdog.heartbeat_s"))
            vc = self._vc
            log_watchdog.debug("Health: voice %s, server %s, state %s, free memory %s MB",
                               "connected" if vc is not None and vc.is_connected() else "not connected",
                               "connected" if self.server.connected else "not connected",
                               self.state, gitinfo.free_memory_mb())

    async def _on_message(self, msg: Message) -> None:
        if msg.author.bot:
            return
        channel_id = msg.channel.id
        allowed = settings.user_allowed(self.values.get_list("discord.allowed_user_ids"), msg.author.id)
        if channel_id == self.values.get_int("discord.command_channel_id"):
            if not allowed:
                return
            output = await self.menu.handle(msg.content)
            for part in pack(output.splitlines()):
                await msg.channel.send(part, allowed_mentions=self.discord.AllowedMentions.none())
            if self._restart_pending:
                await self._close_for_restart()
        elif channel_id == self.values.get_int("discord.text_channel_id"):
            # The text chat of the voice channel is not used: the bot ignores it.
            if not allowed:
                return
            text = msg.content.strip()
            if not text:
                return
            # Accept typed commands in each state. They wait in the queue.
            log_server.info("Typed command: %s", text)
            if self.server.state == SessionState.WORKING:
                await self._set_hourglass(msg, True)
            self._pipeline_busy = True
            self._update_state()
            self._jobs.put_nowait(Job(msg.author.id, text=text, message=msg))

    def _bot_status(self) -> list[str]:
        vc = self._vc
        files = []
        for name in self.plan.names():
            folder = self.plan.folder(name)
            size = sum(p.stat().st_size for p in folder.rglob("*")
                       if p.is_file() and not p.name.endswith((".done", ".download"))) if folder.is_dir() else 0
            files.append(f"{name} ({size // (1024 * 1024)} MB)" if size else f"{name} (missing)")
        levels = logs.levels_now(settings.COMPONENTS)
        return [
            f"uptime: {int(time.monotonic() - self.started)} s",
            f"git commit: {self.commit}",
            f"voice connection: {'connected' if vc is not None and vc.is_connected() else 'not connected'}",
            f"state: {self.state}",
            f"language: {self.language}",
            f"free memory: {gitinfo.free_memory_mb()} MB",
            "model files: " + ", ".join(files),
            "log levels: " + ", ".join(f"{c} {levels[c]}" for c in settings.COMPONENTS),
        ]

    async def run(self) -> int:
        await asyncio.to_thread(self.load_models)
        try:
            await self.bot.start(self.secrets.get("discord_bot_token"))
        except Exception:  # noqa: BLE001
            # After close() for a restart, Pycord can fail on its closed session. That is not an error.
            if self.exit_code != RESTART:
                raise
        finally:
            for task in self._tasks:
                task.cancel()
            await self.channel_log.flush_once()
            await self.channel_log.close_async()
            await self.server.close()
        return self.exit_code


def fetch_models(conf: cfg.ConfigFile, secrets: vault.Secrets) -> int:
    """Download the missing model files. Return 0, or 1 if a file is not available."""
    plan = ModelPlan(conf.get, settings.MODELS_DIR)
    try:
        asyncio.run(downloader.fetch_all(conf.get("models"), plan.names(), settings.MODELS_DIR,
                                         token=secrets.get("hf_token")))
    except (downloader.DownloadError, OSError) as exc:
        log_watchdog.error("Models not available: %s", exc)
        return 1
    return 0


def download_main() -> int:
    """Only the model download: run.sh download."""
    try:
        conf = settings.load()
    except cfg.ConfigError as exc:
        print(f"error {exc}", file=sys.stderr)
        return 1
    logs.setup(conf.get_str_map("logging.levels"), settings.LOG_FILE, settings.COMPONENTS)
    logs.add_handler(logging.StreamHandler(sys.stdout))
    try:
        secrets = vault.from_config(settings.PROJECT, conf.section("credentials")).open(["hf_token"])
    except vault.SecretError as exc:
        log_watchdog.error("Start failed: %s", exc)
        return 1
    return fetch_models(conf, secrets)


def main() -> int:
    try:
        conf = settings.load()
        settings.ca_file(conf.get_str("server.ca_file"))
    except cfg.ConfigError as exc:
        logs.setup({}, settings.LOG_FILE, settings.COMPONENTS)
        logs.get("watchdog").error("Configuration: %s", exc)
        return 1
    logs.setup(conf.get_str_map("logging.levels"), settings.LOG_FILE, settings.COMPONENTS)
    try:
        secrets = vault.from_config(settings.PROJECT, conf.section("credentials")).open()
    except vault.SecretError as exc:
        log_watchdog.error("Start failed: %s", exc)
        return 1
    if fetch_models(conf, secrets) != 0:
        return 1

    async def start() -> int:
        bot = VoiceBot(conf, secrets)
        logs.add_handler(bot.channel_log, by_level=True)
        # After the log channel handler: the start line also goes to the log channel.
        log_watchdog.info("Voice client starts, version %s", gitinfo.version(settings.PROJECT))
        return await bot.run()

    try:
        return asyncio.run(start())
    except KeyboardInterrupt:
        return 0
    except Exception:  # noqa: BLE001 - write the cause to the log, then let the launcher restart
        log_watchdog.exception("The bot stopped with an error")
        return 1
