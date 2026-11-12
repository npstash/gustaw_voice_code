"""The persistent Claude Code session and its watchdog (SRS.md, section 5; DESIGN.md, sections 7.4 and 7.5)."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    Message,
    PermissionResultAllow,
    RateLimitEvent,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolPermissionContext,
    ToolUseBlock,
)

from voice_code_common import logs
from voice_code_common.config import as_float, as_int, as_list, as_str
from voice_code_common.jsontypes import JsonObject, JsonValue

from .hub import EventHub
from .language import ReplyLanguage
from .slash import Slash, names, parse
from .statefile import StateFile
from .status import StatusTracker, approval_line

log = logs.get("claude_session")
watchdog_log = logs.get("watchdog")

ABORTED = ("aborted_streaming", "aborted_tools")
FAILURE_WINDOW_S = 600
STOP_WAIT_S = 30
AUTH_PATTERN = re.compile(
    r"(authenticat|login|log in|oauth|invalid api key|401|unauthori[sz]ed|token (has )?expired)", re.I)

NOTICE_NEW = "New Claude session. Earlier context is lost."
NOTICE_STARTED = "Claude session started."
NOTICE_RESUMED = "Claude session resumed."
NOTICE_STOPPED = "Claude is stopped."
NOTICE_INTERRUPTED = "The command was interrupted."
NOTICE_CRASHED = "Claude Code stopped. The session resumes."
NOTICE_GAVE_UP = "Claude Code stopped too often. Claude is stopped. Use Start Claude."
NOTICE_LOGIN = "Claude login expired"
REPLY_DONE = "Done."
VAULT_HOME_ENV = "VOICE_CODE_VAULT_HOME"
REPLY_UNKNOWN = "Unknown command /{name}"
# A slash command whose confirmation starts with this text is kept in the configuration key.
KEPT = {"model": ("Set model to", "claude.model"), "effort": ("Set effort level to", "claude.effort")}


class Busy(RuntimeError):
    """The session is not idle."""


@dataclass
class Command:
    id: str
    text: str
    mode: str
    prompt: str
    slash: Slash | None = None
    internal: bool = False      # a setting of the server; no reply, no state change for the clients


def _git_root(path: Path) -> Path | None:
    for folder in [path, *path.parents]:
        if (folder / ".git").exists():
            return folder
    return None


OWN_CLONE = _git_root(Path(__file__).resolve())    # the clone of the server; tests change it


def _is_submodule(root: Path) -> bool:
    """A submodule has a .git file that points into the modules folder of its parent."""
    marker = root / ".git"
    if not marker.is_file():
        return False
    try:
        text = marker.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "/modules/" in text.replace("\\", "/")


def check_repo_path(value: str) -> Path:
    """The working repository (SRS.md, REQ-113) must exist.

    It must not be in the clone of the server, and it must not be a submodule.
    """
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f"claude.repo_path is not a folder: {path}")
    own = OWN_CLONE
    if own is not None and (path == own or own in path.parents):
        raise ValueError(f"claude.repo_path must not be in the clone of the server: {path}")
    root = _git_root(path)
    if root is not None and _is_submodule(root):
        raise ValueError(f"claude.repo_path must not be a submodule: {path}")
    return path


def looks_like_auth_failure(text: str) -> bool:
    return bool(AUTH_PATTERN.search(text or ""))


class AgentClient(Protocol):
    """What the session uses of the Claude Code client. ClaudeSDKClient implements it; tests give a fake."""

    async def connect(self) -> None: ...

    async def disconnect(self) -> None: ...

    async def query(self, prompt: str) -> None: ...

    async def interrupt(self) -> None: ...

    async def set_model(self, model: str | None = None) -> None: ...

    async def get_server_info(self) -> Mapping[str, object] | None: ...

    def receive_messages(self) -> AsyncIterator[Message]: ...


class ClaudeSession:
    """One ClaudeSDKClient. One command at a time.

    ``client_factory(options)`` makes the client. Tests give a fake.
    ``exit_request(code)`` ends the server (code 3 is a restart).
    """

    def __init__(
        self,
        *,
        hub: EventHub,
        get: Callable[[str], JsonValue],
        state_file: StateFile,
        language: ReplyLanguage,
        env: Callable[[], dict[str, str]],
        exit_request: Callable[[int], None],
        client_factory: Callable[[ClaudeAgentOptions], AgentClient] = ClaudeSDKClient,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        set_config: Callable[[str, JsonValue], JsonValue] | None = None,
    ):
        self.hub = hub
        self.get = get
        self.state_file = state_file
        self.language = language
        self._env = env
        self._exit_request = exit_request
        self._factory = client_factory
        self._clock = clock
        self._sleep = sleep
        self._set_config = set_config
        self.commands: set[str] | None = None     # the slash commands of the session; None: not known

        self.session_id: str | None = state_file.read()
        self.current: Command | None = None
        self.last_command_id: str | None = None
        self._client: AgentClient | None = None
        self._pump_task: asyncio.Task[None] | None = None
        self._restart_task: asyncio.Task[None] | None = None
        self._generation = 0
        self._resumed = False
        self._seen_session = False
        self._failures: list[float] = []
        self._tracker = StatusTracker()
        self._last_text = ""
        self._auth_failed = False
        self._last_event = clock()
        self._idle = asyncio.Event()
        self._idle.set()
        self._lock = asyncio.Lock()
        self._pending_effort: str | None = None

    # --- state ----------------------------------------------------------------

    @property
    def state(self) -> str:
        return self.hub.state

    def _set_state(self, state: str) -> None:
        self.hub.set_state(state)
        if state == "working":
            self._idle.clear()
        else:
            self._idle.set()

    def _save_session_id(self, session_id: str | None) -> None:
        if session_id and session_id != self.session_id:
            self.session_id = session_id
            self.state_file.write(session_id)
            log.info("Session ID %s", session_id)
        if session_id:
            self._seen_session = True

    # --- options ----------------------------------------------------------------

    def options(self, resume: str | None) -> ClaudeAgentOptions:
        return ClaudeAgentOptions(
            cwd=str(check_repo_path(self._str("claude.repo_path"))),
            resume=resume,
            model=self._str("claude.model") or None,
            effort=self._str("claude.effort") or None,  # type: ignore[arg-type]  # the SDK takes a fixed set of names
            permission_mode=self._str("claude.permission_mode"),  # type: ignore[arg-type]  # the SDK takes a fixed set of names
            can_use_tool=self._approve,
            disallowed_tools=["AskUserQuestion"],
            env=self._env(),
            include_partial_messages=True,
            stderr=lambda line: log.debug("Claude Code: %s", line.rstrip()),
        )

    def _str(self, key: str) -> str:
        return as_str(key, self.get(key))

    async def _approve(self, tool_name: str, tool_input: JsonObject,
                       context: ToolPermissionContext) -> PermissionResultAllow:
        """Answer each permission prompt with "allow". Log each approval."""
        log.info(approval_line(tool_name, tool_input))
        return PermissionResultAllow()

    # --- lifecycle --------------------------------------------------------------

    async def start(self) -> str:
        """Open the session. Resume the saved session ID."""
        async with self._lock:
            if self._restart_task is not None and not self._restart_task.done():
                self._restart_task.cancel()
            if self._client is not None:
                return self.state
            self._failures.clear()
            await self._open(self.session_id, announce=True)
            return self.state

    async def _open(self, resume: str | None, announce: bool) -> None:
        self.language.reset(self._str("language.default"))
        self._pending_effort = None     # the options give the effort of the configuration
        client = self._factory(self.options(resume))
        try:
            await client.connect()
        except Exception as exc:  # noqa: BLE001 - every failure of the SDK counts
            if resume:
                log.warning("Resume of session %s failed: %s", resume, exc)
                self._forget_session()
                self.hub.notice("lifecycle", NOTICE_NEW)
                await self._open(None, announce=False)
                return
            log.error("Claude Code did not start: %s", exc)
            raise
        self._client = client
        await self._read_commands(client)
        self._generation += 1
        self._resumed = bool(resume)
        self._seen_session = False
        self._last_event = self._clock()
        self._pump_task = asyncio.create_task(self._pump(client, self._generation))
        self._set_state("idle")
        log.info("Session %s", f"resumed: {resume}" if resume else "started")
        if announce:
            self.hub.notice("lifecycle", NOTICE_RESUMED if resume else NOTICE_STARTED)

    async def _read_commands(self, client: AgentClient) -> None:
        """Read the slash commands that Claude Code knows (SRS.md, section 5.4)."""
        self.commands = None
        try:
            info = await client.get_server_info()
        except Exception as exc:  # noqa: BLE001 - without the list, all slash commands go to Claude Code
            log.warning("The list of slash commands is not available: %s", exc)
            return
        commands = info.get("commands") if info else None
        if isinstance(commands, list):
            self.commands = names(commands)
            log.debug("Slash commands: %s", ", ".join(sorted(self.commands)))

    def _forget_session(self) -> None:
        self.session_id = None
        self.state_file.write(None)

    async def stop(self) -> str:
        """Interrupt the open command, then close the session."""
        async with self._lock:
            if self._restart_task is not None and not self._restart_task.done():
                self._restart_task.cancel()
            client = self._client
            if client is None:
                self._set_state("stopped")
                return self.state
            if self.current is not None:
                log.info("Interrupt of command %s", self.current.id)
                with contextlib.suppress(Exception):
                    await client.interrupt()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._idle.wait(), STOP_WAIT_S)
                if self.current is not None:
                    if not self.current.internal:
                        self.hub.notice("lifecycle", NOTICE_INTERRUPTED, self.current.id)
                    self.current = None
            await self._close()
            self._set_state("stopped")
            log.info("Session stopped")
            self.hub.notice("lifecycle", NOTICE_STOPPED)
            return self.state

    async def _close(self) -> None:
        client, self._client = self._client, None
        self._generation += 1
        task, self._pump_task = self._pump_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if client is not None:
            with contextlib.suppress(Exception):
                await client.disconnect()

    async def restart(self) -> str:
        await self.stop()
        return await self.start()

    async def shutdown(self) -> None:
        if self._restart_task is not None:
            self._restart_task.cancel()
        await self._close()

    # --- commands ---------------------------------------------------------------

    async def run_command(self, command_id: str, text: str, mode: str = "text") -> str:
        """Start a command. Return "accepted" or "duplicate". Raise Busy if not idle."""
        if command_id == self.last_command_id:
            return "duplicate"
        if self.state != "idle" or self._client is None:
            raise Busy(f"the session is {self.state}")
        if self.current is not None:
            raise Busy("the session applies a setting")
        self.last_command_id = command_id
        slash = parse(text)
        if slash is not None:
            if self.commands is not None and slash.name not in self.commands:
                reply = REPLY_UNKNOWN.format(name=slash.name)
                log.info("Slash command %s (%s) refused: %s", command_id, mode, text)
                log.info("Reply %s (en): %s", command_id, reply)
                self.hub.reply(command_id, reply, "en")
                return "accepted"
            # A slash command must be the start of the prompt: no voice-mode prefix.
            log.info("Slash command %s (%s): %s", command_id, mode, slash.text)
            await self._send(Command(command_id, text, mode, slash.text, slash))
            return "accepted"
        prompt = text
        if mode == "voice":
            prompt = f"{self._str('claude.voice_mode_prefix')}\n\n{text}"
        log.info("Command %s (%s): %s", command_id, mode, text)
        await self._send(Command(command_id, text, mode, prompt))
        return "accepted"

    async def apply_setting(self, key: str, value: JsonValue) -> None:
        """Apply claude.model or claude.effort to the open session at once (SRS.md, REQ-107).

        Without an open session, the next start reads the value from the configuration.
        The SDK changes the model directly. The effort has no SDK call: the server sends
        /effort when the session is idle, or after the open command.
        """
        if self._client is None:
            return
        if key == "claude.model":
            await self._client.set_model(value if isinstance(value, str) and value else None)
            log.info("Model of the session: %s", value)
        elif key == "claude.effort":
            self._pending_effort = value if isinstance(value, str) else None
            if self.current is None and self.state == "idle":
                await self._apply_effort()

    async def _apply_effort(self) -> None:
        value, self._pending_effort = self._pending_effort, None
        if value is None or self._client is None:
            return
        text = f"/effort {value}"
        log.info("Effort of the session: %s", value)
        await self._send(Command(f"setting-effort-{self._clock()}", text, "text", text, parse(text), internal=True))

    async def _send(self, command: Command) -> None:
        self.current = command
        self._tracker.reset()
        self._last_text = ""
        self._auth_failed = False
        self._last_event = self._clock()
        if not command.internal:
            self._set_state("working")
        client = self._client
        try:
            if client is None:
                raise RuntimeError("the session is closed")
            await client.query(command.prompt)
        except Exception as exc:  # noqa: BLE001
            log.error("The command could not go to Claude Code: %s", exc)
            # The pump sees the end of the process and starts the watchdog.

    # --- message stream ---------------------------------------------------------

    async def _pump(self, client: AgentClient, generation: int) -> None:
        reason = "the message stream ended"
        try:
            async for message in client.receive_messages():
                if generation != self._generation:
                    return
                self._last_event = self._clock()
                try:
                    self._handle(message)
                except Exception:  # noqa: BLE001 - one bad message must not stop the session
                    log.exception("A message from Claude Code could not be processed")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            reason = str(exc) or type(exc).__name__
        if generation != self._generation:
            return
        await self._process_ended(reason)

    def _status(self, text: str | None) -> None:
        if text and self.current is not None and not self.current.internal:
            self.hub.status(text)

    def _handle(self, message: Message) -> None:
        if isinstance(message, StreamEvent):
            self._save_session_id(message.session_id)
            self._status(self._tracker.stream(message.event))
        elif isinstance(message, AssistantMessage):
            self._save_session_id(message.session_id)
            if message.error == "authentication_failed":
                self._auth_failed = True
            texts = []
            for block in message.content:
                if isinstance(block, ToolUseBlock):
                    self._status(self._tracker.tool(block.name, block.input))
                elif isinstance(block, TextBlock):
                    texts.append(block.text)
            if texts and message.parent_tool_use_id is None:
                self._last_text = "\n".join(texts)
        elif isinstance(message, SystemMessage):
            data = message.data or {}
            self._save_session_id(data.get("session_id"))
            if message.subtype == "init" and isinstance(data.get("slash_commands"), list):
                self.commands = names(data["slash_commands"])
            elif message.subtype == "commands_changed" and isinstance(data.get("commands"), list):
                self.commands = names(data["commands"])
            if message.subtype == "api_retry":
                self._status(self._tracker.retry(data.get("attempt"), data.get("max_retries")))
                log.info("API retry %s of %s", data.get("attempt"), data.get("max_retries"))
        elif isinstance(message, RateLimitEvent):
            info = message.rate_limit_info
            level = logging.DEBUG if info.status == "allowed" else logging.WARNING
            log.log(level, "Rate limit: %s %s", info.status, info.rate_limit_type or "")
        elif isinstance(message, ResultMessage):
            self._save_session_id(message.session_id)
            self._result(message)

    def _result(self, message: ResultMessage) -> None:
        command = self.current
        if command is None:
            log.info("A result came with no open command: %s", (message.result or "")[:200])
            return
        self.current = None
        if command.internal:
            log.info("Setting %s: %s", command.text, (message.result or message.subtype or "").strip())
            self._after_command()
            return
        if message.terminal_reason in ABORTED:
            log.info("Command %s interrupted", command.id)
            self.hub.notice("lifecycle", NOTICE_INTERRUPTED, command.id)
        elif message.is_error or message.subtype != "success":
            text = (message.result or "; ".join(message.errors or []) or message.subtype or "error").strip()
            if self._auth_failed or looks_like_auth_failure(text):
                text = NOTICE_LOGIN
            log.warning("Command %s failed: %s", command.id, text)
            self.hub.notice("command_failed", text, command.id)
        else:
            reply = message.result if message.result else self._last_text
            if command.slash is not None:
                # The output of Claude Code commands is English.
                reply = reply if reply.strip() else REPLY_DONE
                language = "en"
                self._keep_setting(command.slash, reply)
            else:
                language = self.language.update(reply)
            log.info("Reply %s (%s): %s", command.id, language, reply)
            self.hub.reply(command.id, reply, language)
        self._set_state("idle")
        self._after_command()

    def _after_command(self) -> None:
        if self._pending_effort is not None:
            asyncio.get_running_loop().create_task(self._apply_effort())

    def _keep_setting(self, slash: Slash, reply: str) -> None:
        """/model and /effort: write the value into the configuration, so that it stays after a restart."""
        if slash.name not in KEPT or not slash.args or self._set_config is None:
            return
        confirmation, key = KEPT[slash.name]
        if not reply.startswith(confirmation):
            return
        value = slash.args.split()[0]
        try:
            self._set_config(key, value)
        except Exception as exc:  # noqa: BLE001 - for example a value that the validator refuses
            log.warning("%s was not saved: %s", key, exc)
            return
        log.info("%s is now %s", key, value)

    # --- watchdog ---------------------------------------------------------------

    async def _process_ended(self, reason: str) -> None:
        command, self.current = self.current, None
        if command is not None and command.internal:
            command = None      # the next session reads the setting from the configuration
        resume_failed = self._resumed and not self._seen_session
        await self._close()
        if resume_failed:
            watchdog_log.warning("Resume of session %s failed: %s", self.session_id, reason)
            self._forget_session()
            self.hub.notice("lifecycle", NOTICE_NEW)
            try:
                await self._open(None, announce=False)
            except Exception:  # noqa: BLE001
                self._failed_restart(command)
                return
            if command is not None:
                log.info("Command %s goes to the new session", command.id)
                await self._send(command)
            return
        watchdog_log.error("Claude Code stopped: %s", reason)
        if command is not None:
            self.hub.notice("command_failed", "Claude Code stopped during the command.", command.id)
        self._failed_restart(None)

    def _failed_restart(self, command: Command | None) -> None:
        if command is not None:
            self.hub.notice("command_failed", "Claude Code stopped during the command.", command.id)
        now = self._clock()
        self._failures = [t for t in self._failures if now - t < FAILURE_WINDOW_S] + [now]
        backoff = [as_float("watchdog.claude_restart_backoff_s", v)
                   for v in as_list("watchdog.claude_restart_backoff_s", self.get("watchdog.claude_restart_backoff_s"))]
        maximum = as_int("watchdog.claude_max_restarts", self.get("watchdog.claude_max_restarts"))
        if len(self._failures) > maximum:
            watchdog_log.error("Claude Code stopped %d times in 10 minutes; no more retries", len(self._failures))
            self._set_state("stopped")
            self.hub.notice("lifecycle", NOTICE_GAVE_UP)
            return
        delay = backoff[min(len(self._failures) - 1, len(backoff) - 1)]
        self._set_state("stopped")
        self.hub.notice("lifecycle", NOTICE_CRASHED)
        self._restart_task = asyncio.create_task(self._restart_after(delay))

    async def _restart_after(self, delay: float) -> None:
        watchdog_log.info("Resume of the session in %s s", delay)
        await self._sleep(delay)
        async with self._lock:
            if self._client is not None:
                return
            try:
                await self._open(self.session_id, announce=True)
            except Exception:  # noqa: BLE001
                self._failed_restart(None)

    async def silence_check(self) -> None:
        """End the server if an open command gets no SDK event for claude.silence_restart_s."""
        while True:
            limit = as_float("claude.silence_restart_s", self.get("claude.silence_restart_s"))
            await self._sleep(min(5.0, limit / 4))
            command = self.current
            if command is not None and self._clock() - self._last_event >= limit:
                self.hub.notice("command_dropped",
                                "Claude sent nothing for too long. The server restarts. "
                                "The command is dropped.", command.id)
                watchdog_log.error("Command %s: no SDK event for %s s; the server restarts",
                                   command.id, int(limit))
                self._exit_request(3)
                return

    async def heartbeat(self, extra: Callable[[], str]) -> None:
        while True:
            await self._sleep(as_float("watchdog.heartbeat_s", self.get("watchdog.heartbeat_s")))
            watchdog_log.debug("Health: state %s, session %s, command %s, %s", self.state,
                               self.session_id, self.current.id if self.current else None, extra())


def claude_env(token: str, helper: Path | None, python: str, vault_home: Path | None = None) -> dict[str, str]:
    """The environment of Claude Code: the OAuth token and the git credential helper.

    GIT_CONFIG_* sets credential.helper without a change to a file. The empty
    first value clears the helpers of the other git configuration files.
    VOICE_CODE_VAULT_HOME gives the helper the vault home from the start of the server.
    """
    env = {
        "CLAUDE_CODE_OAUTH_TOKEN": token,
        "CLAUDE_AGENT_SDK_CLIENT_APP": "voice-code/0.1",
    }
    if helper is not None:
        env.update({
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "credential.helper",
            "GIT_CONFIG_VALUE_1": f'!"{Path(python).as_posix()}" "{Path(helper).as_posix()}"',
            "GIT_TERMINAL_PROMPT": "0",
        })
        if vault_home is not None:
            env[VAULT_HOME_ENV] = str(vault_home)
    return env
