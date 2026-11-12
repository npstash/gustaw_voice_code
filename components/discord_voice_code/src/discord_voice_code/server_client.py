"""The server layer of the voice client (DESIGN.md, sections 5.2 and 6.1).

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

import aiohttp

from voice_code_common import logs, messages, sse
from voice_code_common.jsontypes import JsonObject, JsonValue

log = logs.get("server_client")

EventHandler = Callable[[str, JsonObject], Awaitable[None] | None]

DELIVERY_TIMEOUT_S = 30.0      # DELIVERY_TIMEOUT (SRS.md, REQ-027)
DELIVERY_NOTICE_S = 5.0        # DELIVERY_NOTICE_INTERVAL
RETRY_PAUSE_S = 1.0
# The reason of a delivery failure for each state that the client knows.
STATE_REASONS = {None: "unreachable", "stopped": "stopped", "working": "busy"}


class ServerError(RuntimeError):
    """The server did not accept a request."""


class Unreachable(ServerError):
    """The server did not answer."""


class DeliveryFailed(ServerError):
    """A command did not go to Claude. ``reason``: unreachable, busy, stopped or refused."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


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
    ):
        self.url = url.rstrip("/")
        self.ssl_context = ssl_context
        self.auth_header = aiohttp.encode_basic_auth(user, password)
        self.reconnect_s = reconnect_s
        self.on_event = on_event
        self.on_connection = on_connection
        self.request_timeout_s = request_timeout_s
        self.state: str | None = None
        self.latest_status: JsonObject | None = None
        self.connected = False
        self._state_changed = asyncio.Condition()
        self._http: aiohttp.ClientSession | None = None
        self._task: asyncio.Task[None] | None = None

    def _client(self) -> aiohttp.ClientSession:
        if self._http is None:
            raise ServerError("the client is not started")
        return self._http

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
                async with self._client().get(self.url + "/events", timeout=timeout) as response:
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

    async def _event(self, event: str, body: JsonValue) -> None:
        try:
            messages.validate_event(event, body)
        except messages.MessageError as exc:
            log.error("Server event not correct: %s", exc)
            return
        if not isinstance(body, dict):
            log.error("Server event not correct: the body of %s is no object", event)
            return
        if event == "state":
            log.debug("Server state %s", body["state"])
            state = body["state"]
            await self._set_state(state if isinstance(state, str) else None)
        elif event == "status":
            self.latest_status = body
            log.info("Status: %s", body["text"])
        elif event == "reply":
            log.info("Reply (%s): %s", body["language"], body["message"])
        elif event == "notice":
            log.info("Notice (%s): %s", body["kind"], body["text"])
        # A "log" event is not logged here: the server keeps its own log file (SRS.md, REQ-087).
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

    async def send_command(
        self,
        text: str,
        mode: str,
        on_wait: Callable[[str], None] | None = None,
        on_queued: Callable[[bool], None] | None = None,
        timeout_s: float = DELIVERY_TIMEOUT_S,
        notice_s: float = DELIVERY_NOTICE_S,
    ) -> str:
        """Send one command. Return its ID (SRS.md, REQ-027).

        Send only when the server reports idle. Try again until ``timeout_s`` ends.
        A retry sends the same command with the same ID. ``on_wait(reason)`` is
        called every ``notice_s`` while the command waits. At the end of ``timeout_s``,
        raise DeliveryFailed with the last reason.

        With ``on_queued`` (typed commands, SRS.md, REQ-045), a busy server does not
        count: the command waits in a queue with no time limit. ``on_queued(True)`` is
        called when the command starts to wait for the busy server, ``on_queued(False)``
        when it stops. If the reason changes from busy, a new ``timeout_s`` starts.
        """
        command_id = str(uuid.uuid4())
        body: JsonObject = messages.validate("CommandRequest", {"id": command_id, "text": text, "mode": mode})
        progress: dict[str, str] = {"reason": "unreachable", "detail": ""}

        async def notices() -> None:
            elapsed = 0.0
            while elapsed + notice_s < timeout_s:
                await asyncio.sleep(notice_s)
                elapsed += notice_s
                log.info("Command %s waits: %s", command_id, progress["reason"])
                if on_wait is not None:
                    on_wait(progress["reason"])

        while True:
            ticker = asyncio.create_task(notices()) if on_wait is not None else None
            try:
                result = await asyncio.wait_for(self._deliver(body, progress, on_queued is not None), timeout_s)
            except asyncio.TimeoutError:
                raise DeliveryFailed(progress["reason"], progress["detail"]) from None
            finally:
                if ticker is not None:
                    ticker.cancel()
            if result == "busy":
                log.info("Command %s waits in the queue: the server is busy", command_id)
                if on_queued is not None:
                    on_queued(True)
                try:
                    result = await self._deliver_queued(body, progress)
                finally:
                    if on_queued is not None:
                        on_queued(False)
            if result == "sent":
                log.info("Command sent %s (%s): %s", command_id, mode, text)
                return command_id

    async def _post(self, body: JsonObject, progress: dict[str, str]) -> str:
        """Send the command one time. Return "sent", "busy" or "unreachable"."""
        try:
            status, answer = await self._request("POST", "/commands", body)
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            log.warning("No answer to command %s: %s", body["id"], exc)
            progress.update(reason="unreachable", detail=str(exc))
            return "unreachable"
        if status == 202:
            messages.validate("CommandAccepted", answer)
            return "sent"
        if status == 409:
            # The state that this client knows is old, or the server applies a setting.
            progress.update(reason="busy", detail=self._error_text(status, answer))
            return "busy"
        raise DeliveryFailed("refused", self._error_text(status, answer))

    async def _deliver(self, body: JsonObject, progress: dict[str, str], stop_on_busy: bool) -> str:
        """Try until the command is sent. With ``stop_on_busy``, return "busy" when the server is busy."""
        while True:
            if self.state != "idle":
                progress["reason"] = STATE_REASONS.get(self.state, "busy")
                if stop_on_busy and progress["reason"] == "busy":
                    return "busy"
                await self.wait_state(lambda s: s == "idle")
                continue
            result = await self._post(body, progress)
            if result == "sent" or (result == "busy" and stop_on_busy):
                return result
            if result == "busy":
                with contextlib.suppress(asyncio.TimeoutError):
                    await self.wait_state(lambda s: s != "idle", RETRY_PAUSE_S)
            else:
                await asyncio.sleep(RETRY_PAUSE_S)

    async def _deliver_queued(self, body: JsonObject, progress: dict[str, str]) -> str:
        """Wait while the server is busy, then send. Return "sent", or "other" for another reason."""
        while True:
            if self.state == "working":
                await self.wait_state(lambda s: s != "working")
                continue
            if self.state != "idle":
                progress["reason"] = STATE_REASONS.get(self.state, "busy")
                return "other"
            result = await self._post(body, progress)
            if result != "busy":
                return "sent" if result == "sent" else "other"
            with contextlib.suppress(asyncio.TimeoutError):
                await self.wait_state(lambda s: s != "idle", RETRY_PAUSE_S)

    # --- other calls ----------------------------------------------------------------

    async def _request(self, method: str, path: str, body: JsonValue = None) -> tuple[int, JsonValue]:
        timeout = aiohttp.ClientTimeout(total=self.request_timeout_s)
        data = json.dumps(body, ensure_ascii=False) if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else None
        async with self._client().request(method, self.url + path, timeout=timeout, data=data,
                                          headers=headers) as response:
            try:
                answer: JsonValue = await response.json(content_type=None)
            except (json.JSONDecodeError, aiohttp.ContentTypeError):
                answer = None
            return response.status, answer

    @staticmethod
    def _error_text(status: int, answer: JsonValue) -> str:
        if isinstance(answer, dict) and "message" in answer:
            return f"{status} {answer.get('error', '')}: {answer['message']}"
        return f"the server answered {status}"

    async def _call(self, method: str, path: str, schema: str, body: JsonValue = None) -> JsonObject:
        try:
            status, answer = await self._request(method, path, body)
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise Unreachable(f"the server is not reachable: {exc}") from None
        if status not in (200, 202):
            raise ServerError(self._error_text(status, answer))
        result = messages.validate(schema, answer)
        if not isinstance(result, dict):
            raise ServerError(f"the answer to {path} is no object")
        return result

    async def status(self) -> JsonObject:
        return await self._call("GET", "/status", "ServerStatus")

    async def session(self, action: str) -> JsonObject:
        return await self._call("POST", f"/session/{action}", "SessionResult")

    async def restart_server(self) -> JsonObject:
        return await self._call("POST", "/server/restart", "RestartResult")

    async def config(self) -> list[JsonObject]:
        values = (await self._call("GET", "/config", "ConfigValues"))["values"]
        if not isinstance(values, list) or not all(isinstance(v, dict) for v in values):
            raise ServerError("the configuration of the server is not a list of objects")
        return [v for v in values if isinstance(v, dict)]

    async def config_value(self, key: str) -> JsonValue:
        return (await self._call("GET", f"/config/{key}", "ConfigValue"))["value"]

    async def set_config(self, key: str, value: JsonValue) -> JsonObject:
        body = messages.validate("ConfigSetRequest", {"value": value})
        return await self._call("PUT", f"/config/{key}", "ConfigSetResult", body)
