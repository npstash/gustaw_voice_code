"""The server layer of the voice client (DESIGN.md, sections 12.1-12.6).

Commands, the event stream, reconnects and the calls to the server API.
This module loads no Discord library, no audio library and no model.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import ssl
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from voice_code_common import logs, messages, sse

log = logs.get("server_client")
server_log = logs.get("server")       # the log lines of the Claude server, from log events

EventHandler = Callable[[str, dict], Awaitable[None] | None]


class ServerError(RuntimeError):
    """The server did not accept a request."""


class NotIdle(ServerError):
    """The server is not idle."""


class Unreachable(ServerError):
    """The server did not answer."""


class ServerClient:
    """One HTTPS client and one open event stream.

    ``on_event(event, body)`` gets each event of the stream.
    ``on_connection(connected)`` gets each change of the stream connection.
    """

    def __init__(
        self,
        url: str,
        ssl_context: ssl.SSLContext,
        user: str,
        password: str,
        *,
        reconnect_s: Callable[[], float] = lambda: 5.0,
        on_event: EventHandler | None = None,
        on_connection: Callable[[bool], Awaitable[None] | None] | None = None,
        request_timeout_s: float = 15.0,
        command_attempts: int = 5,
        stopped_grace_s: float = 10.0,
    ):
        self.url = url.rstrip("/")
        self.ssl_context = ssl_context
        self.auth_header = aiohttp.encode_basic_auth(user, password)
        self.reconnect_s = reconnect_s
        self.on_event = on_event
        self.on_connection = on_connection
        self.request_timeout_s = request_timeout_s
        self.command_attempts = command_attempts
        self.stopped_grace_s = stopped_grace_s
        self.state: str | None = None
        self.latest_status: dict | None = None
        self.connected = False
        self._state_changed = asyncio.Condition()
        self._http: aiohttp.ClientSession | None = None
        self._task: asyncio.Task | None = None

    # --- lifecycle ----------------------------------------------------------------

    async def start(self) -> None:
        self._http = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=self.ssl_context),
            headers={"Authorization": self.auth_header})
        self._task = asyncio.create_task(self._events_loop())

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
        if self._http is not None:
            await self._http.close()

    # --- event stream -------------------------------------------------------------

    async def _set_connected(self, value: bool) -> None:
        if value == self.connected:
            return
        self.connected = value
        log.info("Server event stream %s", "connected" if value else "disconnected")
        if self.on_connection is not None:
            result = self.on_connection(value)
            if asyncio.iscoroutine(result):
                await result
        if not value:
            await self._set_state(None)

    async def _set_state(self, state: str | None) -> None:
        async with self._state_changed:
            self.state = state
            self._state_changed.notify_all()

    async def _events_loop(self) -> None:
        while True:
            try:
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=self.request_timeout_s,
                                                sock_read=60)
                async with self._http.get(self.url + "/events", timeout=timeout) as response:
                    if response.status != 200:
                        raise ServerError(f"the event stream answered {response.status}")
                    await self._set_connected(True)
                    async for event, body in sse.read_events(response.content):
                        await self._event(event, body)
                    raise ServerError("the event stream ended")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - each failure means: connect again
                if self.connected:
                    log.warning("Server connection lost: %s", exc)
                else:
                    log.debug("Server not reachable: %s", exc)
                await self._set_connected(False)
            await asyncio.sleep(self.reconnect_s())

    async def _event(self, event: str, body: Any) -> None:
        try:
            messages.validate_event(event, body)
        except messages.MessageError as exc:
            log.error("Server event not correct: %s", exc)
            return
        if event == "state":
            log.debug("Server state %s", body["state"])
            await self._set_state(body["state"])
        elif event == "status":
            self.latest_status = body
            if body["kind"] == "error":
                # The log event of the same line goes to the log channel (DESIGN.md, section 14.3).
                log.debug("Server error status: %s", body["text"])
            else:
                log.info("Status: %s", body["text"])
        elif event == "reply":
            log.info("Reply (%s): %s", body["language"], body["message"])
        elif event == "notice":
            log.info("Notice (%s): %s", body["kind"], body["text"])
        elif event == "log":
            # The server levels selected this line. The component "server" passes all levels.
            server_log.log(logs.level_number(body["level"]), "%s: %s", body["component"], body["message"])
        if self.on_event is not None:
            result = self.on_event(event, body)
            if asyncio.iscoroutine(result):
                await result

    async def wait_state(self, check: Callable[[str | None], bool], timeout: float | None = None) -> str | None:
        async def wait() -> str | None:
            async with self._state_changed:
                await self._state_changed.wait_for(lambda: check(self.state))
                return self.state
        return await asyncio.wait_for(wait(), timeout)

    async def wait_connected(self, timeout: float) -> bool:
        try:
            await self.wait_state(lambda s: s is not None, timeout)
            return True
        except asyncio.TimeoutError:
            return False

    # --- commands -----------------------------------------------------------------

    async def send_command(self, text: str, mode: str, wait_idle_s: float = 30.0) -> str:
        """Send one command. Return its ID.

        Send only when the server reports idle. If no answer comes, send the
        same command with the same ID again.
        """
        command_id = str(uuid.uuid4())
        body = messages.validate("CommandRequest", {"id": command_id, "text": text, "mode": mode})
        for attempt in range(1, self.command_attempts + 1):
            if self.state == "stopped":
                # The server can be in the start of the session. Wait a short time.
                try:
                    await self.wait_state(lambda s: s != "stopped", self.stopped_grace_s)
                except asyncio.TimeoutError:
                    raise NotIdle("Claude is stopped") from None
            try:
                await self.wait_state(lambda s: s == "idle", wait_idle_s)
            except asyncio.TimeoutError:
                if self.state is None:
                    raise Unreachable("the server is not reachable") from None
                raise NotIdle(f"the server is {self.state}") from None
            try:
                status, answer = await self._request("POST", "/commands", body)
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.warning("No answer to command %s (attempt %d): %s", command_id, attempt, exc)
                await asyncio.sleep(min(2 * attempt, 10))
                continue
            if status == 202:
                messages.validate("CommandAccepted", answer)
                log.info("Command sent %s (%s): %s", command_id, mode, text)
                return command_id
            if status == 409:
                # The state that this client knows is old. Wait for the next idle state.
                await self._set_state("working" if self.state == "idle" else self.state)
                continue
            raise ServerError(self._error_text(status, answer))
        raise Unreachable("the server did not accept the command")

    # --- other calls ----------------------------------------------------------------

    async def _request(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        timeout = aiohttp.ClientTimeout(total=self.request_timeout_s)
        kwargs = {"timeout": timeout}
        if body is not None:
            kwargs["data"] = json.dumps(body, ensure_ascii=False)
            kwargs["headers"] = {"Content-Type": "application/json"}
        async with self._http.request(method, self.url + path, **kwargs) as response:
            try:
                answer = await response.json(content_type=None)
            except (json.JSONDecodeError, aiohttp.ContentTypeError):
                answer = None
            return response.status, answer

    @staticmethod
    def _error_text(status: int, answer: Any) -> str:
        if isinstance(answer, dict) and "message" in answer:
            return f"{status} {answer.get('error', '')}: {answer['message']}"
        return f"the server answered {status}"

    async def _call(self, method: str, path: str, schema: str, body: Any = None) -> dict:
        try:
            status, answer = await self._request(method, path, body)
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise Unreachable(f"the server is not reachable: {exc}") from None
        if status not in (200, 202):
            raise ServerError(self._error_text(status, answer))
        return messages.validate(schema, answer)

    async def status(self) -> dict:
        return await self._call("GET", "/status", "ServerStatus")

    async def session(self, action: str) -> dict:
        return await self._call("POST", f"/session/{action}", "SessionResult")

    async def restart_server(self) -> dict:
        return await self._call("POST", "/server/restart", "RestartResult")

    async def config(self) -> list[dict]:
        return (await self._call("GET", "/config", "ConfigValues"))["values"]

    async def config_value(self, key: str) -> Any:
        return (await self._call("GET", f"/config/{key}", "ConfigValue"))["value"]

    async def set_config(self, key: str, value: Any) -> dict:
        body = messages.validate("ConfigSetRequest", {"value": value})
        return await self._call("PUT", f"/config/{key}", "ConfigSetResult", body)
