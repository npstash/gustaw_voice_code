"""The Claude Code process of one session and its watchdog (DESIGN.md, sections 5.1, 7.4 and 7.5).

One `SessionProcess` exists for each session that this server used since its start. It holds
at most one `ClaudeSDKClient`. It keeps the last command ID for the life of the server.
`session.Sessions` makes the objects and gives them the events of the hub.

Call each function in the event loop. Each log line names the session ID of the agent API.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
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

from .catalogue import ChatStoreError, SessionCatalogue, SessionNotFoundError, SessionState
from .hub import SessionEvents
from .language import Detect, ReplyLanguage
from .slash import Slash, names, parse
from .status import StatusTracker, approval_line

log = logs.get("claude_session")
watchdog_log = logs.get("watchdog")

ABORTED = ("aborted_streaming", "aborted_tools")
FAILURE_WINDOW_S = 600          # CLAUDE_RESTART_WINDOW
DELETE_WAIT_S = 5.0             # the time for the interrupt and the end of the command at a delete
INTERRUPT_WAIT_S = 5.0          # the time for the answer of Claude Code to an interrupt
# The time for the end of a Claude Code process. The SDK needs a maximum of 20 s: it closes the
# input, then it sends SIGTERM, then SIGKILL. A shorter time can leave a process that runs.
DISCONNECT_WAIT_S = 25.0
CLOSE_STEP_S = 1.0              # the close check reads SESSION_CLOSE_GRACE again after this time
AUTH_PATTERN = re.compile(
    r"(authenticat|login|log in|oauth|invalid api key|401|unauthori[sz]ed|token (has )?expired)", re.I)
# The error text of Claude Code for a resume ID that its session store does not have.
# With claude_agent_sdk 0.2.159, connect raises ResultError with this text.
RESUME_PATTERN = re.compile(r"no conversation found", re.I)

NOTICE_NEW = "New Claude session. Earlier context is lost."
NOTICE_RESUMED = "Claude session resumed."
NOTICE_INTERRUPTED = "The command was interrupted."
NOTICE_CRASHED = "Claude Code stopped. The session resumes."
NOTICE_GAVE_UP = "Claude Code stopped too often. The session is stopped. Send a command to start it again."
NOTICE_LOGIN = "Claude login expired"
NOTICE_COMMAND_CRASHED = "Claude Code stopped during the command."
NOTICE_NOT_STARTED = "Claude Code did not start: {reason}"
NOTICE_DROPPED = "Claude sent nothing for too long. The Claude Code process of the session restarts. " \
                 "The command is dropped."
REPLY_DONE = "Done."
REPLY_UNKNOWN = "Unknown command /{name}"
# A slash command whose confirmation starts with this text is kept in the configuration key.
KEPT = {"model": ("Set model to", "claude.model"), "effort": ("Set effort level to", "claude.effort")}


class Busy(RuntimeError):
    """The session is not idle. The API answers 409 busy."""


@dataclass
class Command:
    id: str
    text: str
    mode: str
    prompt: str
    slash: Slash | None = None
    internal: bool = False      # a setting of the server; no reply, no state change for the clients
    sent: bool = False          # the prompt went to Claude Code


def looks_like_auth_failure(text: str) -> bool:
    return bool(AUTH_PATTERN.search(text or ""))


def session_state(value: str) -> SessionState:
    """Give the state of the schema for a state text of the hub."""
    if value == "working":
        return "working"
    if value == "stopped":
        return "stopped"
    return "idle"


class AgentClient(Protocol):
    """What a process uses of the Claude Code client. ClaudeSDKClient implements it; tests give a fake."""

    async def connect(self) -> None: ...

    async def disconnect(self) -> None: ...

    async def query(self, prompt: str) -> None: ...

    async def interrupt(self) -> None: ...

    async def set_model(self, model: str | None = None) -> None: ...

    async def get_server_info(self) -> Mapping[str, object] | None: ...

    def receive_messages(self) -> AsyncIterator[Message]: ...


@dataclass(frozen=True)
class ProcessContext:
    """The parts of the server that each process uses."""

    hub: SessionEvents
    catalogue: SessionCatalogue
    get: Callable[[str], JsonValue]                         # a value of the configuration
    env: Callable[[], dict[str, str]]                       # the environment of Claude Code
    detect: Detect                                          # the language detector
    client_factory: Callable[[ClaudeAgentOptions], AgentClient]
    clock: Callable[[], float]
    sleep: Callable[[float], Awaitable[None]]
    spawn: Callable[[Coroutine[object, object, None]], asyncio.Task[None]]  # a task that ends at shutdown
    set_config: Callable[[str, JsonValue, str], JsonValue] | None = None   # key, value, origin session


class SessionProcess:
    """The Claude Code process of one session. One command at a time.

    States (decisions D1 to D3): no process gives ``idle``. A command gives ``working``.
    ``stopped`` comes only when the watchdog gives up. Then only a command starts the process again.
    """

    def __init__(self, session_id: str, context: ProcessContext) -> None:
        self.session_id = session_id
        self._ctx = context
        self.commands: set[str] | None = None     # the slash commands of the session; None: not known
        self.current: Command | None = None
        self.last_command_id: str | None = None
        self.claude_session_id: str | None = None
        self.language = ReplyLanguage(self._str("language.default"),
                                      lambda: as_float("language.threshold", self._ctx.get("language.threshold")),
                                      context.detect)
        self._client: AgentClient | None = None
        self._pump_task: asyncio.Task[None] | None = None
        self._opening: asyncio.Task[None] | None = None
        self._restart_task: asyncio.Task[None] | None = None
        self._close_task: asyncio.Task[None] | None = None
        self._generation = 0
        self._resumed = False
        self._seen_session = False
        self._skip_resume: str | None = None      # a Claude session ID whose resume failed
        self._failures: list[float] = []
        self._tracker = StatusTracker()
        self._last_text = ""
        self._auth_failed = False
        self.last_event = context.clock()
        self._done = asyncio.Event()
        self._done.set()
        self._pending_effort: str | None = None
        self._ended = False                       # the session is deleted or the server stops
        # One start or one end of a Claude Code process at a time. A start waits for the end
        # of the earlier process.
        self._switch = asyncio.Lock()

    # --- state ----------------------------------------------------------------

    @property
    def state(self) -> SessionState:
        return session_state(self._ctx.hub.state(self.session_id))

    @property
    def is_open(self) -> bool:
        """The process runs."""
        return self._client is not None

    @property
    def active(self) -> bool:
        """The process runs or starts."""
        return self._client is not None or _running(self._opening)

    def _set_state(self, state: SessionState) -> None:
        self._ctx.hub.set_state(self.session_id, state)

    def _clear_current(self) -> Command | None:
        command, self.current = self.current, None
        self._done.set()
        return command

    def _str(self, key: str) -> str:
        return as_str(key, self._ctx.get(key))

    def _streams(self) -> int:
        return self._ctx.hub.stream_count(self.session_id)

    def _in_use(self) -> bool:
        """A stream of the session is open or a command runs."""
        return self._streams() > 0 or self.current is not None

    def _note_session(self, claude_session_id: object) -> bool:
        """Note a Claude session ID of a message. Return True if it is new."""
        if not isinstance(claude_session_id, str) or not claude_session_id:
            return False
        self._seen_session = True
        if claude_session_id == self.claude_session_id:
            return False
        self.claude_session_id = claude_session_id
        log.info("Session %s: Claude session ID %s", self.session_id, claude_session_id)
        return True

    async def _bind(self) -> None:
        """Bind the current Claude chat to the session (decisions C1 to C4)."""
        claude_session_id = self.claude_session_id
        if claude_session_id is None or self._ended:
            return
        try:
            await self._ctx.catalogue.bind(self.session_id, claude_session_id)
        except SessionNotFoundError:
            log.warning("Session %s: the session is not known; the Claude chat %s is not bound",
                        self.session_id, claude_session_id)
        except ChatStoreError as exc:
            log.warning("Session %s: the Claude chat %s is not bound: %s", self.session_id, claude_session_id, exc)

    # --- options ----------------------------------------------------------------

    def options(self, cwd: Path, resume: str | None) -> ClaudeAgentOptions:
        session_id = self.session_id
        return ClaudeAgentOptions(
            cwd=str(cwd),
            resume=resume,
            model=self._str("claude.model") or None,
            effort=self._str("claude.effort") or None,  # type: ignore[arg-type]  # the SDK takes a fixed set of names
            permission_mode=self._str("claude.permission_mode"),  # type: ignore[arg-type]  # the SDK takes a fixed set of names
            can_use_tool=self._approve,
            disallowed_tools=["AskUserQuestion"],
            env=self._ctx.env(),
            include_partial_messages=True,
            stderr=lambda line: log.debug("Session %s: Claude Code: %s", session_id, line.rstrip()),
        )

    async def _approve(self, tool_name: str, tool_input: JsonObject,
                       context: ToolPermissionContext) -> PermissionResultAllow:
        """Answer each permission prompt with "allow". Log each approval."""
        log.info("Session %s: %s", self.session_id, approval_line(tool_name, tool_input))
        return PermissionResultAllow()

    # --- start and end ----------------------------------------------------------

    def request_start(self) -> None:
        """Start the process for a stream (SRS.md, REQ-148). Do nothing in ``stopped`` (decision D2)."""
        self.cancel_close()
        if self._ended or self.active or _running(self._restart_task) or self.state == "stopped":
            return
        self._launch()

    def _launch(self, announce: bool = False) -> None:
        """Start the process in a task. After the start, send the open command if it is not sent."""
        self._opening = self._ctx.spawn(self._open_and_send(announce))

    async def _open_and_send(self, announce: bool) -> None:
        try:
            await self._open(announce)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - every failure of the SDK counts
            reason = str(exc) or type(exc).__name__
            watchdog_log.error("Session %s: Claude Code did not start: %s", self.session_id, reason)
            command = self._clear_current()
            if command is not None and not command.internal:
                self._ctx.hub.notice(self.session_id, "command_failed",
                                     NOTICE_NOT_STARTED.format(reason=reason), command.id)
            if isinstance(exc, SessionNotFoundError):
                self._set_state("idle")
                return
            self._failed()
            return
        finally:
            if self._opening is asyncio.current_task():
                self._opening = None
        if self._ended:
            return
        command = self.current
        if command is not None and not command.sent:
            await self._send(command)
        elif command is None and self._pending_effort is not None:
            await self._apply_effort()
        else:
            self.check_close()

    async def _open(self, announce: bool) -> None:
        """Start Claude Code with the resume of the current Claude chat (SRS.md, REQ-111)."""
        record = await self._ctx.catalogue.get(self.session_id)
        if record is None:
            raise SessionNotFoundError(self.session_id)
        resume = record.claude_session_id
        if resume is not None and resume == self._skip_resume:
            resume = None
        self.claude_session_id = record.claude_session_id if resume is not None else None
        self.language.reset(self._str("language.default"))
        self._pending_effort = None     # the options give the effort of the configuration
        options = self.options(record.workspace_path, resume)
        try:
            client = await self._connect(options)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - every failure of the SDK counts
            reason = str(exc) or type(exc).__name__
            # Only the error text of Claude Code shows a failed resume. A different error is a
            # failed start: a new Claude chat deletes the earlier chat (decision C4).
            if resume is None or not RESUME_PATTERN.search(reason):
                raise
            self._resume_failed(resume, reason)
            resume = None
            options = self.options(record.workspace_path, None)
            client = await self._connect(options)
        if self._ended:
            await self._release(client, None)
            return
        self._client = client
        await self._read_commands(client)
        await self._late_settings(options)
        self._generation += 1
        self._resumed = resume is not None
        self._seen_session = False
        self.last_event = self._ctx.clock()
        self._pump_task = self._ctx.spawn(self._pump(client, self._generation))
        if self.current is None or self.current.internal:
            self._set_state("idle")
        log.info("Session %s: Claude Code %s", self.session_id, f"resumed {resume}" if resume else "started")
        if announce:
            self._ctx.hub.notice(self.session_id, "lifecycle", NOTICE_RESUMED)

    async def _connect(self, options: ClaudeAgentOptions) -> AgentClient:
        async with self._switch:
            client = self._ctx.client_factory(options)
            try:
                await client.connect()
            except BaseException:
                await _disconnect(client)
                raise
            return client

    async def _late_settings(self, options: ClaudeAgentOptions) -> None:
        """Apply a change of claude.model or claude.effort that came during the start."""
        model = self._str("claude.model") or None
        if model != options.model:
            await self.apply_setting("claude.model", model)
        effort = self._str("claude.effort") or None
        if effort != options.effort:
            self._pending_effort = effort

    def _resume_failed(self, resume: str, reason: str) -> None:
        """The resume failed: the next start makes a new Claude chat (SRS.md, REQ-111)."""
        log.warning("Session %s: resume of the Claude session %s failed: %s", self.session_id, resume, reason)
        self._skip_resume = resume
        self.claude_session_id = None
        self._ctx.hub.notice(self.session_id, "lifecycle", NOTICE_NEW)

    async def _read_commands(self, client: AgentClient) -> None:
        """Read the slash commands that Claude Code knows (SRS.md, section 5.4)."""
        self.commands = None
        try:
            info = await client.get_server_info()
        except Exception as exc:  # noqa: BLE001 - without the list, all slash commands go to Claude Code
            log.warning("Session %s: the list of slash commands is not available: %s", self.session_id, exc)
            return
        commands = info.get("commands") if info else None
        if isinstance(commands, list):
            self.commands = names(commands)
            log.debug("Session %s: slash commands: %s", self.session_id, ", ".join(sorted(self.commands)))

    def _detach(self) -> tuple[AgentClient | None, asyncio.Task[None] | None]:
        """Take the process away from the session. Give its client and its pump to `_release`.

        After this call the session has no process, and a message of the earlier pump is stale.
        Change the state of the session before the first ``await`` that follows this call.
        """
        client, self._client = self._client, None
        self._generation += 1
        pump, self._pump_task = self._pump_task, None
        return client, pump

    async def _release(self, client: AgentClient | None, pump: asyncio.Task[None] | None) -> None:
        """End a process that `_detach` gave. The pump ends with no watchdog action.

        With no client, wait for the end of each earlier process.
        """
        async with self._switch:
            if pump is not None and pump is not asyncio.current_task():
                pump.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await pump
            if client is not None:
                await _disconnect(client)

    def cancel_close(self) -> None:
        _cancel(self._close_task)
        self._close_task = None

    def check_close(self) -> None:
        """Start the close timer if no stream is open and no command runs (SRS.md, REQ-148)."""
        if self._ended or not self.active or self._in_use() or _running(self._close_task):
            return
        self._close_task = self._ctx.spawn(self._close_after_grace())

    async def _close_after_grace(self) -> None:
        since = self._ctx.clock()
        while True:
            grace = as_float("server.session_close_grace_s", self._ctx.get("server.session_close_grace_s"))
            left = since + grace - self._ctx.clock()
            if left <= 0:
                break
            await self._ctx.sleep(min(left, CLOSE_STEP_S))
            if self._in_use():
                self._close_task = None
                return
        self._close_task = None
        if self._in_use() or not self.active:
            return
        if _running(self._opening):
            return          # the start ends with a new close check
        client, pump = self._detach()
        self._set_state("idle")
        log.info("Session %s: Claude Code ends: no stream and no command for %s s", self.session_id,
                 _seconds(self._ctx.clock() - since))
        await self._release(client, pump)

    async def end(self, interrupt: bool) -> None:
        """End the process for a delete (``interrupt``) or a shutdown. The object is not used again."""
        self._ended = True
        self.cancel_close()
        _cancel(self._restart_task)
        self._restart_task = None
        opening, self._opening = self._opening, None
        if opening is not None and opening is not asyncio.current_task():
            opening.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await opening
        command = self.current
        if interrupt and command is not None:
            client = self._client
            if client is not None and command.sent:
                log.info("Session %s: interrupt of command %s", self.session_id, command.id)
                with contextlib.suppress(Exception):    # also the timeout
                    await asyncio.wait_for(self._interrupt_and_wait(client), DELETE_WAIT_S)
            command = self._clear_current()
            if command is not None and not command.internal:
                self._ctx.hub.notice(self.session_id, "lifecycle", NOTICE_INTERRUPTED, command.id)
        self._clear_current()
        client, pump = self._detach()
        if interrupt and self.state == "working":
            self._set_state("idle")     # the session stays usable if the delete of the chat fails
        await self._release(client, pump)

    async def _interrupt_and_wait(self, client: AgentClient) -> None:
        await client.interrupt()
        await self._done.wait()

    # --- commands ---------------------------------------------------------------

    async def run_command(self, command_id: str, text: str, mode: str = "text") -> str:
        """Start a command. Return "accepted" or "duplicate". Raise Busy if the session is not idle.

        Without a process, the command starts it (SRS.md, REQ-148) and the answer does not wait
        for the start. In ``stopped``, a command starts the process with a new failure count (D2).
        """
        if command_id == self.last_command_id:
            return "duplicate"
        if self._ended:
            raise SessionNotFoundError(self.session_id)
        state = self.state
        if state == "working":
            raise Busy(f"the session is {state}")
        if self.current is not None:
            raise Busy("the session applies a setting")
        if state == "stopped":
            self._failures.clear()
            watchdog_log.info("Session %s: a command starts the stopped session again", self.session_id)
        self.last_command_id = command_id
        self.cancel_close()
        slash = parse(text)
        if slash is not None:
            if self.commands is not None and slash.name not in self.commands:
                reply = REPLY_UNKNOWN.format(name=slash.name)
                log.info("Session %s: slash command %s (%s) refused: %s", self.session_id, command_id, mode, text)
                log.info("Session %s: reply %s (en): %s", self.session_id, command_id, reply)
                if state == "stopped":
                    self._set_state("idle")
                self._ctx.hub.reply(self.session_id, command_id, reply, "en")
                self.check_close()
                return "accepted"
            # A slash command must be the start of the prompt: no voice-mode prefix.
            log.info("Session %s: slash command %s (%s): %s", self.session_id, command_id, mode, slash.text)
            command = Command(command_id, text, mode, slash.text, slash)
        else:
            prompt = text
            if mode == "voice":
                prompt = f"{self._str('claude.voice_mode_prefix')}\n\n{text}"
            log.info("Session %s: command %s (%s): %s", self.session_id, command_id, mode, text)
            command = Command(command_id, text, mode, prompt)
        if self._client is not None:
            await self._send(command)
            return "accepted"
        self.current = command
        self._done.clear()
        self._set_state("working")
        _cancel(self._restart_task)
        self._restart_task = None
        if not _running(self._opening):
            self._launch()
        return "accepted"

    async def interrupt(self) -> SessionState:
        """Interrupt the open command. With no command or no process, do nothing (decision B5)."""
        command, client = self.current, self._client
        if command is None or command.internal or client is None or not command.sent:
            return self.state
        log.info("Session %s: interrupt of command %s", self.session_id, command.id)
        try:
            await asyncio.wait_for(client.interrupt(), INTERRUPT_WAIT_S)
        except Exception as exc:  # noqa: BLE001 - the watchdog handles a process that ended
            log.warning("Session %s: the interrupt failed: %s", self.session_id, str(exc) or type(exc).__name__)
        return self.state

    async def apply_setting(self, key: str, value: JsonValue) -> None:
        """Apply claude.model or claude.effort to the open process (SRS.md, REQ-107).

        Without a process, the next start reads the value from the configuration.
        The SDK changes the model directly. The effort has no SDK call: the process sends
        /effort when the session is idle, or after the open command.
        """
        if self._client is None:
            return
        if key == "claude.model":
            try:
                await self._client.set_model(value if isinstance(value, str) and value else None)
            except Exception as exc:  # noqa: BLE001 - the next start reads the configuration
                log.warning("Session %s: the model is not changed: %s", self.session_id, exc)
                return
            log.info("Session %s: model %s", self.session_id, value)
        elif key == "claude.effort":
            self._pending_effort = value if isinstance(value, str) else None
            if self.current is None and self.state == "idle":
                await self._apply_effort()

    async def _apply_effort(self) -> None:
        """Send /effort if the session is idle. If not, the value waits for the end of the command."""
        if self._client is None or self.current is not None or self.state != "idle":
            return
        value, self._pending_effort = self._pending_effort, None
        if not value:
            return
        text = f"/effort {value}"
        log.info("Session %s: effort %s", self.session_id, value)
        await self._send(Command(f"setting-effort-{self._ctx.clock()}", text, "text", text, parse(text),
                                 internal=True))

    async def _send(self, command: Command) -> None:
        self.cancel_close()
        self.current = command
        self._done.clear()
        command.sent = True
        self._tracker.reset()
        self._last_text = ""
        self._auth_failed = False
        self.last_event = self._ctx.clock()
        if not command.internal:
            self._set_state("working")
        client = self._client
        try:
            if client is None:
                raise RuntimeError("the process is closed")
            await client.query(command.prompt)
        except Exception as exc:  # noqa: BLE001
            log.error("Session %s: the command %s could not go to Claude Code: %s", self.session_id, command.id, exc)
            # The pump sees the end of the process and starts the watchdog.

    # --- message stream ---------------------------------------------------------

    async def _pump(self, client: AgentClient, generation: int) -> None:
        reason = "the message stream ended"
        try:
            async for message in client.receive_messages():
                if generation != self._generation:
                    return
                self.last_event = self._ctx.clock()
                try:
                    await self._handle(message)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - one bad message must not stop the session
                    log.exception("Session %s: a message from Claude Code could not be processed", self.session_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            reason = str(exc) or type(exc).__name__
        if generation != self._generation:
            return
        await self._process_ended(reason)

    def _status(self, text: str | None) -> None:
        if text and self.current is not None and not self.current.internal:
            self._ctx.hub.status(self.session_id, text)

    async def _handle(self, message: Message) -> None:
        if isinstance(message, StreamEvent):
            if self._note_session(message.session_id):
                await self._bind()
            self._status(self._tracker.stream(message.event))
        elif isinstance(message, AssistantMessage):
            if self._note_session(message.session_id):
                await self._bind()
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
            new = self._note_session(data.get("session_id"))
            if message.subtype == "init" and isinstance(data.get("slash_commands"), list):
                self.commands = names(data["slash_commands"])
            elif message.subtype == "commands_changed" and isinstance(data.get("commands"), list):
                self.commands = names(data["commands"])
            if message.subtype == "api_retry":
                self._status(self._tracker.retry(data.get("attempt"), data.get("max_retries")))
                log.info("Session %s: API retry %s of %s", self.session_id, data.get("attempt"),
                         data.get("max_retries"))
            if new or message.subtype == "init":
                await self._bind()
        elif isinstance(message, RateLimitEvent):
            info = message.rate_limit_info
            level = logging.DEBUG if info.status == "allowed" else logging.WARNING
            log.log(level, "Session %s: rate limit: %s %s", self.session_id, info.status, info.rate_limit_type or "")
        elif isinstance(message, ResultMessage):
            self._note_session(message.session_id)
            self._result(message)
            await self._bind()
            self._after_command()

    def _result(self, message: ResultMessage) -> None:
        command = self.current
        if command is None:
            log.info("Session %s: a result came with no open command: %s", self.session_id,
                     (message.result or "")[:200])
            return
        self._clear_current()
        if command.internal:
            log.info("Session %s: setting %s: %s", self.session_id, command.text,
                     (message.result or message.subtype or "").strip())
            return
        try:
            self._publish_result(command, message)
        except Exception:  # noqa: BLE001 - e.g. an event that the schema refuses; the session must not stay working
            log.exception("Session %s: the result of command %s could not be sent", self.session_id, command.id)
        self._set_state("idle")

    def _publish_result(self, command: Command, message: ResultMessage) -> None:
        if message.terminal_reason in ABORTED:
            log.info("Session %s: command %s interrupted", self.session_id, command.id)
            self._ctx.hub.notice(self.session_id, "lifecycle", NOTICE_INTERRUPTED, command.id)
        elif message.is_error or message.subtype != "success":
            text = (message.result or "; ".join(message.errors or []) or message.subtype or "error").strip()
            if self._auth_failed or looks_like_auth_failure(text):
                text = NOTICE_LOGIN
            log.warning("Session %s: command %s failed: %s", self.session_id, command.id, text)
            self._ctx.hub.notice(self.session_id, "command_failed", text, command.id)
        else:
            reply = message.result if message.result else self._last_text
            if command.slash is not None:
                # The output of Claude Code commands is English.
                reply = reply if reply.strip() else REPLY_DONE
                language = "en"
                self._keep_setting(command.slash, reply)
            else:
                language = self.language.update(reply)
            log.info("Session %s: reply %s (%s): %s", self.session_id, command.id, language, reply)
            self._ctx.hub.reply(self.session_id, command.id, reply, language)

    def _after_command(self) -> None:
        if self.current is not None or self._ended:
            return
        if self._pending_effort is not None and self._client is not None:
            self._ctx.spawn(self._apply_effort())
            return
        self.check_close()

    def _keep_setting(self, slash: Slash, reply: str) -> None:
        """/model and /effort: write the value into the configuration, so that it stays after a restart."""
        if slash.name not in KEPT or not slash.args or self._ctx.set_config is None:
            return
        confirmation, key = KEPT[slash.name]
        if not reply.startswith(confirmation):
            return
        value = slash.args.split()[0]
        try:
            self._ctx.set_config(key, value, self.session_id)
        except Exception as exc:  # noqa: BLE001 - for example a value that the validator refuses
            log.warning("Session %s: %s was not saved: %s", self.session_id, key, exc)
            return
        if key == "claude.effort":
            self._pending_effort = None     # an effort that waits is older than the value of this session
        log.info("Session %s: %s is now %s", self.session_id, key, value)

    # --- watchdog ---------------------------------------------------------------

    async def _process_ended(self, reason: str) -> None:
        """The process ended with no request of the server: a crash (DESIGN.md, section 7.4)."""
        command = self.current
        if command is not None and command.internal:
            self._clear_current()
            command = None      # the next process reads the setting from the configuration
        # A crash before the first message is a failed resume only with the error text of Claude Code.
        # A failed resume deletes the earlier chat (decision C4).
        resume_failed = self._resumed and not self._seen_session and bool(RESUME_PATTERN.search(reason))
        resume = self.claude_session_id
        # First change the state with no ``await``. Then end the process. A command or a stream
        # that comes during the end of the process sees the new state.
        client, _ = self._detach()      # the pump is this task
        try:
            self._after_end(command, reason, resume if resume_failed else None)
        finally:
            await self._release(client, None)

    def _after_end(self, command: Command | None, reason: str, failed_resume: str | None) -> None:
        """Do the watchdog action for a process that ended. ``failed_resume``: the resume ID that failed."""
        resume = failed_resume
        if self._ended:
            self._done.set()        # a delete waits for the end of the command
            return
        if resume is not None:
            self._resume_failed(resume, reason)
            if not self._in_use():
                self._set_state("idle")
                return
            if command is not None:
                command.sent = False        # the command goes to the new Claude chat
                log.info("Session %s: command %s goes to the new Claude chat", self.session_id, command.id)
            self._launch()
            return
        if command is None and self._streams() == 0:
            # Decision D3: nobody uses the session. The next stream or command resumes it.
            watchdog_log.info("Session %s: Claude Code ended with no stream and no command: %s",
                              self.session_id, reason)
            self._set_state("idle")
            return
        watchdog_log.error("Session %s: Claude Code stopped: %s", self.session_id, reason)
        if command is not None:
            self._clear_current()
            self._ctx.hub.notice(self.session_id, "command_failed", NOTICE_COMMAND_CRASHED, command.id)
        self._failed()

    def _failed(self) -> None:
        """Count a failure. Resume after the back-off, or give up (CLAUDE_MAX_RESTARTS)."""
        if self._ended:
            return
        now = self._ctx.clock()
        self._failures = [t for t in self._failures if now - t < FAILURE_WINDOW_S] + [now]
        key = "watchdog.claude_restart_backoff_s"
        backoff = [as_float(key, v) for v in as_list(key, self._ctx.get(key))]
        maximum = as_int("watchdog.claude_max_restarts", self._ctx.get("watchdog.claude_max_restarts"))
        if len(self._failures) > maximum:
            watchdog_log.error("Session %s: Claude Code stopped %d times in %d minutes; no more restarts",
                               self.session_id, len(self._failures), FAILURE_WINDOW_S // 60)
            self._set_state("stopped")
            self._ctx.hub.notice(self.session_id, "lifecycle", NOTICE_GAVE_UP)
            return
        delay = backoff[min(len(self._failures) - 1, len(backoff) - 1)]
        self._set_state("idle")
        self._ctx.hub.notice(self.session_id, "lifecycle", NOTICE_CRASHED)
        self._restart_task = self._ctx.spawn(self._restart_after(delay))

    async def _restart_after(self, delay: float) -> None:
        watchdog_log.info("Session %s: resume in %s s", self.session_id, delay)
        await self._ctx.sleep(delay)
        self._restart_task = None
        if self._ended or self.active:
            return
        if not self._in_use():
            watchdog_log.info("Session %s: no stream and no command; no resume", self.session_id)
            return
        self._launch(announce=True)

    async def silence_restart(self, limit: float) -> None:
        """End the process of a command with no SDK event for ``limit`` s (DESIGN.md, section 7.5)."""
        command = self._clear_current()
        if command is not None and not command.internal:
            self._ctx.hub.notice(self.session_id, "command_dropped", NOTICE_DROPPED, command.id)
            watchdog_log.error("Session %s: command %s: no SDK event for %s s; the process restarts",
                               self.session_id, command.id, _seconds(limit))
        else:
            watchdog_log.error("Session %s: no SDK event for %s s; the process restarts", self.session_id,
                               _seconds(limit))
        client, pump = self._detach()
        self._set_state("idle")
        if self._streams() > 0 and not self._ended:
            self._launch()          # the start waits for the end of the earlier process
        await self._release(client, pump)


def _running(task: asyncio.Task[None] | None) -> bool:
    return task is not None and not task.done()


def _cancel(task: asyncio.Task[None] | None) -> None:
    if task is not None and not task.done() and task is not asyncio.current_task():
        task.cancel()


def _seconds(value: float) -> str:
    return f"{value:g}"


async def _disconnect(client: AgentClient) -> None:
    with contextlib.suppress(Exception, asyncio.TimeoutError):
        await asyncio.wait_for(client.disconnect(), DISCONNECT_WAIT_S)
