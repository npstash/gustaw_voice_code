"""The Claude Code processes of the sessions (SRS.md, REQ-147, REQ-148; DESIGN.md, sections 5.1, 7.4 and 7.5).

`Sessions` holds one `process.SessionProcess` for each session that the server used since its
start. It starts a process at the first stream or the first command of a session. It runs the
silence check and the heartbeat of all processes. `api` and `app` use it through `SessionManager`.
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Protocol

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

from voice_code_common import logs
from voice_code_common.config import as_float
from voice_code_common.jsontypes import JsonValue

from .catalogue import SessionCatalogue, SessionNotFoundError, SessionState
from .hub import SessionEvents
from .language import Detect
from .process import (
    AgentClient,
    Busy,
    ProcessContext,
    SessionProcess,
    looks_like_auth_failure,
    session_state,
)

__all__ = ["AgentClient", "Busy", "SessionManager", "Sessions", "claude_env", "looks_like_auth_failure"]

log = logs.get("claude_session")
watchdog_log = logs.get("watchdog")

VAULT_HOME_ENV = "VOICE_CODE_VAULT_HOME"
SILENCE_STEP_S = 5.0        # the longest time between two silence checks


class SessionManager(Protocol):
    """What `api` and `app` use of the processes of the sessions.

    The functions that take a session ID raise SessionNotFoundError for a session that the
    catalogue does not know. The API answers 404.
    """

    def state(self, session_id: str) -> SessionState:
        """Give the state of a session. A session with no process is ``idle`` (decision D1)."""
        ...

    def open_sessions(self) -> int:
        """Give the number of open Claude Code processes."""
        ...

    async def run_command(self, session_id: str, command_id: str, text: str, mode: str = "text") -> str:
        """Run a command. Give "accepted" or "duplicate". Raise Busy (409) if the session is not idle."""
        ...

    async def interrupt(self, session_id: str) -> SessionState:
        """Interrupt the running command. Give the state. No command or no process: no action (B5)."""
        ...

    async def delete(self, session_id: str) -> bool:
        """End the process, delete the session and end its streams. Give False if it does not exist."""
        ...

    async def apply_setting(self, key: str, value: JsonValue, origin: str | None = None) -> None:
        """Apply ``claude.model`` or ``claude.effort`` to each open process. Ignore other keys.

        Skip the session ``origin``: it ran the slash command that gave the value.
        """
        ...

    def set_detector(self, detect: Detect) -> None:
        """Use this language detector for all sessions."""
        ...

    async def silence_check(self) -> None:
        """Run the silence check of all processes until the task is cancelled (DESIGN.md, section 7.5)."""
        ...

    async def heartbeat(self, extra: Callable[[], str] | None = None) -> None:
        """Write the heartbeat log line until the task is cancelled. ``extra`` adds text to the line."""
        ...

    async def shutdown(self) -> None:
        """End all processes and the tasks of the sessions."""
        ...


class Sessions(SessionManager):
    """The processes of all sessions. Implements SessionManager.

    The constructor sets the stream listener of the hub and the state source of the catalogue.
    ``get`` gives a configuration value. ``env`` gives the environment of Claude Code: put no
    HOME and no CLAUDE_CONFIG_DIR into it (see catalogue.SdkChatStore).
    ``client_factory``, ``clock`` and ``sleep`` are for tests.
    """

    def __init__(
        self,
        *,
        hub: SessionEvents,
        catalogue: SessionCatalogue,
        get: Callable[[str], JsonValue],
        env: Callable[[], dict[str, str]],
        detect: Detect,
        set_config: Callable[[str, JsonValue, str], JsonValue] | None = None,
        client_factory: Callable[[ClaudeAgentOptions], AgentClient] = ClaudeSDKClient,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._hub = hub
        self._catalogue = catalogue
        self._get = get
        self._detect = detect
        self._clock = clock
        self._sleep = sleep
        self._tasks: set[asyncio.Task[None]] = set()
        self._processes: dict[str, SessionProcess] = {}
        self._deleted: set[str] = set()     # a deleted session gets no new process
        self._lock = asyncio.Lock()
        self._closed = False
        self._context = ProcessContext(
            hub=hub, catalogue=catalogue, get=get, env=env, detect=self._language, client_factory=client_factory,
            clock=clock, sleep=sleep, spawn=self._spawn, set_config=set_config)
        hub.set_streams_listener(self._streams_changed)
        catalogue.set_state_source(self.state)

    # --- helpers ----------------------------------------------------------------

    def _language(self, text: str) -> tuple[str, float] | None:
        return self._detect(text)

    def _spawn(self, work: Coroutine[object, object, None]) -> asyncio.Task[None]:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            log.error("A task of a session failed: %s: %s", type(error).__name__, error)

    async def _process(self, session_id: str) -> SessionProcess:
        """Give the process object of a session. Raise SessionNotFoundError."""
        known = self._processes.get(session_id)
        if known is not None:
            return known
        async with self._lock:
            known = self._processes.get(session_id)
            if known is not None:
                return known
            if self._closed or session_id in self._deleted or await self._catalogue.get(session_id) is None:
                raise SessionNotFoundError(session_id)
            known = self._processes.get(session_id)
            if known is None:
                known = self._processes[session_id] = SessionProcess(session_id, self._context)
            return known

    def _streams_changed(self, session_id: str, count: int) -> None:
        """The listener of the hub. It runs in the call of the hub: it only starts tasks."""
        process = self._processes.get(session_id)
        if count == 0:
            if process is not None:
                process.check_close()
            return
        if process is not None:
            process.request_start()
            return
        if not self._closed:
            self._spawn(self._start_for_stream(session_id))

    async def _start_for_stream(self, session_id: str) -> None:
        try:
            process = await self._process(session_id)
        except SessionNotFoundError:
            log.warning("Session %s: a stream names a session that does not exist", session_id)
            return
        if self._hub.stream_count(session_id) > 0:
            process.request_start()

    # --- SessionManager ---------------------------------------------------------

    def state(self, session_id: str) -> SessionState:
        return session_state(self._hub.state(session_id))

    def open_sessions(self) -> int:
        return sum(1 for process in self._processes.values() if process.is_open)

    async def run_command(self, session_id: str, command_id: str, text: str, mode: str = "text") -> str:
        process = await self._process(session_id)
        return await process.run_command(command_id, text, mode)

    async def interrupt(self, session_id: str) -> SessionState:
        process = self._processes.get(session_id)
        if process is None:
            if await self._catalogue.get(session_id) is None:
                raise SessionNotFoundError(session_id)
            return self.state(session_id)
        return await process.interrupt()

    async def delete(self, session_id: str) -> bool:
        async with self._lock:
            self._deleted.add(session_id)       # no new process during the delete
            process = self._processes.pop(session_id, None)
        try:
            # First end the process: Claude Code writes the chat file again at its end.
            if process is not None:
                await process.end(interrupt=True)
            found = await self._catalogue.delete(session_id)
        except BaseException:
            self._deleted.discard(session_id)   # the session still exists
            raise
        if not found and process is None:
            self._deleted.discard(session_id)
            return False
        self._hub.forget(session_id)            # this also ends the streams
        return True

    async def apply_setting(self, key: str, value: JsonValue, origin: str | None = None) -> None:
        if key not in ("claude.model", "claude.effort"):
            return
        for session_id, process in list(self._processes.items()):
            if session_id != origin:
                await process.apply_setting(key, value)

    def set_detector(self, detect: Detect) -> None:
        self._detect = detect

    async def silence_check(self) -> None:
        while True:
            limit = as_float("claude.silence_restart_s", self._get("claude.silence_restart_s"))
            await self._sleep(min(SILENCE_STEP_S, limit / 4))
            now = self._clock()
            for process in list(self._processes.values()):
                if process.current is not None and process.is_open and now - process.last_event >= limit:
                    try:
                        await process.silence_restart(limit)
                    except Exception as exc:  # noqa: BLE001 - the check of the other sessions must continue
                        watchdog_log.error("Session %s: the silence restart failed: %s: %s", process.session_id,
                                           type(exc).__name__, exc)

    async def heartbeat(self, extra: Callable[[], str] | None = None) -> None:
        while True:
            await self._sleep(as_float("watchdog.heartbeat_s", self._get("watchdog.heartbeat_s")))
            watchdog_log.debug("%s", self.health(extra))

    def health(self, extra: Callable[[], str] | None = None) -> str:
        """Give the heartbeat line: the number of open processes and the state of each."""
        parts = []
        for session_id, process in sorted(self._processes.items()):
            if process.is_open:
                command = process.current.id if process.current is not None and not process.current.internal else None
                parts.append(f"{session_id} {process.state}" + (f" command {command}" if command else ""))
        line = f"Health: {len(parts)} open processes"
        if parts:
            line += ": " + ", ".join(parts)
        if extra is not None:
            line += f"; {extra()}"
        return line

    async def shutdown(self) -> None:
        self._closed = True
        results = await asyncio.gather(*(process.end(interrupt=False) for process in self._processes.values()),
                                       return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                log.error("The end of a Claude Code process failed: %s: %s", type(result).__name__, result)
        tasks = [task for task in self._tasks if task is not asyncio.current_task()]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task


def claude_env(token: str, helper: Path | None, python: str, vault_home: Path | None = None) -> dict[str, str]:
    """The environment of Claude Code: the OAuth token and the git credential helper.

    GIT_CONFIG_* sets credential.helper without a change to a file. The empty
    first value clears the helpers of the other git configuration files.
    VOICE_CODE_VAULT_HOME gives the helper the vault home from the start of the server.
    The environment has no HOME and no CLAUDE_CONFIG_DIR: Claude Code uses the session store of the server.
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
