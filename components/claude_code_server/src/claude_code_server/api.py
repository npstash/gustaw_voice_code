"""The agent API of the server (DESIGN.md, section 6.1).

HTTP with no TLS and no authentication. The Agent Broker calls it on the local machine.
Each answer body is checked against the schema of the Agent Broker.
The streams send no heartbeat: the connection is local (DESIGN of the Agent Broker, section 6.2).
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Protocol

from aiohttp import web

from voice_code_common import config as cfg
from voice_code_common import logs, messages, sse
from voice_code_common.jsontypes import JsonObject, JsonValue

from .catalogue import ChatStoreError, SessionCatalogue, SessionNotFoundError
from .hub import StreamSource, Subscriber
from .session import Busy, SessionManager
from .workspace import InvalidWorkspaceError, WorkspaceNotFoundError

log = logs.get("api")
DISCONNECT_CHECK_S = 0.5    # the interval to look for a client that left; the server writes no heartbeat


class ConfigPort(Protocol):
    """What the routes use of the configuration."""

    def items(self) -> list[tuple[str, JsonValue]]: ...


class ServerPort(Protocol):
    """What the routes use of the server. The class Server of ``app`` implements it."""

    @property
    def hub(self) -> StreamSource: ...

    @property
    def sessions(self) -> SessionManager: ...

    @property
    def catalogue(self) -> SessionCatalogue: ...

    @property
    def config(self) -> ConfigPort: ...

    @property
    def version(self) -> str: ...

    def uptime_s(self) -> int: ...

    def applies_at_restart(self, key: str) -> bool: ...

    async def set_config(self, key: str, value: JsonValue) -> JsonValue: ...


def _json(name: str, body: JsonObject, status: int = 200) -> web.Response:
    messages.validate(name, body)
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


def _error(status: int, error: str, message: str) -> web.Response:
    return _json("ErrorResponse", {"error": error, "message": message}, status)


def _text(body: JsonObject, key: str, default: str | None = None) -> str:
    value = body.get(key, default)
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value


def _unknown_session(session_id: str) -> web.Response:
    return _error(404, "not_found", f"no session {session_id}")


def _stops() -> web.Response:
    return _error(503, "agent_unavailable", "the server stops")


class Api:
    """The routes. ``server`` gives the sessions, the catalogue, the hub, the configuration and the facts."""

    def __init__(self, server: ServerPort):
        self.server = server
        self._streams: set[Subscriber] = set()
        self._closing = False

    def close_streams(self) -> None:
        """End each open stream for the stop of the server. Refuse each new stream.

        A stream writes the events that wait in its queue. Then it ends.
        """
        self._closing = True
        for sub in list(self._streams):
            self.server.hub.unsubscribe(sub)

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._errors])
        app.add_routes([
            web.get("/status", self.status),
            web.get("/events", self.agent_events),
            web.post("/sessions", self.session_create),
            web.get("/sessions", self.session_list),
            web.get("/sessions/{id}", self.session_get),
            web.delete("/sessions/{id}", self.session_delete),
            web.get("/sessions/{id}/events", self.session_events),
            web.post("/sessions/{id}/commands", self.session_command),
            web.post("/sessions/{id}/interrupt", self.session_interrupt),
            web.get("/config", self.config_all),
            web.get("/config/{key}", self.config_get),
            web.put("/config/{key}", self.config_put),
        ])
        return app

    @web.middleware
    async def _errors(self, request: web.Request,
                      handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
        log.debug("%s %s from %s", request.method, request.path, request.remote)
        try:
            return await handler(request)
        except web.HTTPNotFound:
            return _error(404, "not_found", f"no such path: {request.path}")
        except web.HTTPMethodNotAllowed:
            return _error(404, "not_found", f"no such operation: {request.method} {request.path}")
        except SessionNotFoundError as exc:
            return _unknown_session(str(exc.args[0]) if exc.args else request.path)
        except ChatStoreError as exc:
            # The error values have no internal error. The Agent Broker passes only 400, 404 and 409.
            # It treats each other status as an agent that is not available.
            log.error("The session store failed: %s %s: %s", request.method, request.path, exc)
            return _error(503, "agent_unavailable", str(exc))
        except web.HTTPException as exc:
            if 400 <= exc.status < 500:
                # For example a body that is too large. The answer stays an ErrorResponse.
                return _error(400, "bad_request", f"{exc.status} {exc.reason}")
            raise
        except Exception as exc:  # noqa: BLE001 - the answer must stay an ErrorResponse
            log.exception("Request failed: %s %s", request.method, request.path)
            return _error(500, "agent_unavailable", f"{type(exc).__name__}: {exc}")

    async def _body(self, request: web.Request, name: str) -> JsonObject:
        try:
            body: JsonObject = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("the body is not JSON") from None
        messages.validate(name, body)
        return body

    # --- status ---------------------------------------------------------------------

    async def status(self, request: web.Request) -> web.Response:
        return _json("AgentStatus", {
            "uptime_s": self.server.uptime_s(),
            "version": self.server.version,
            "open_sessions": self.server.sessions.open_sessions(),
        })

    # --- sessions -------------------------------------------------------------------

    async def session_create(self, request: web.Request) -> web.Response:
        try:
            body = await self._body(request, "SessionCreateRequest")
            force = body.get("force", False)
            record = await self.server.catalogue.create(_text(body, "client"), _text(body, "workspace"),
                                                        force is True)
        except WorkspaceNotFoundError as exc:
            if self.server.catalogue.root_error is not None:
                # The ERROR line of the start came before the Agent Broker opened the agent stream.
                # This line goes to the agent stream now (decision B4).
                log.error("POST /sessions is refused: the workspace root is not usable: %s", exc)
            return _error(404, "workspace_not_found", str(exc))
        except (InvalidWorkspaceError, ValueError, messages.MessageError) as exc:
            return _error(400, "bad_request", str(exc))
        return _json("Session", self.server.catalogue.body(record), 201)

    async def session_list(self, request: web.Request) -> web.Response:
        records = await self.server.catalogue.list()
        return _json("SessionList", self.server.catalogue.list_body(records))

    async def session_get(self, request: web.Request) -> web.Response:
        session_id = request.match_info["id"]
        record = await self.server.catalogue.get(session_id)
        if record is None:
            return _unknown_session(session_id)
        return _json("Session", self.server.catalogue.body(record))

    async def session_delete(self, request: web.Request) -> web.Response:
        session_id = request.match_info["id"]
        if not await self.server.sessions.delete(session_id):
            return _unknown_session(session_id)
        return web.Response(status=204)

    async def session_command(self, request: web.Request) -> web.Response:
        session_id = request.match_info["id"]
        try:
            body = await self._body(request, "CommandRequest")
            command_id = _text(body, "id")
            status = await self.server.sessions.run_command(session_id, command_id, _text(body, "text"),
                                                            _text(body, "mode", "text"))
        except Busy as exc:
            return _error(409, "busy", str(exc))
        except (ValueError, messages.MessageError) as exc:
            return _error(400, "bad_request", str(exc))
        return _json("CommandAccepted", {"id": command_id, "status": status}, 202)

    async def session_interrupt(self, request: web.Request) -> web.Response:
        state = await self.server.sessions.interrupt(request.match_info["id"])
        return _json("SessionResult", {"session_state": state})

    # --- streams --------------------------------------------------------------------

    async def session_events(self, request: web.Request) -> web.StreamResponse:
        session_id = request.match_info["id"]
        if await self.server.catalogue.get(session_id) is None:
            return _unknown_session(session_id)
        if self._closing:
            return _stops()
        hub = self.server.hub
        sub = hub.subscribe(session_id)
        log.info("Stream of session %s opened by %s", session_id, request.remote)
        try:
            return await self._stream(request, sub, session_id)
        finally:
            hub.unsubscribe(sub)
            log.info("Stream of session %s closed: %s", session_id, request.remote)

    async def agent_events(self, request: web.Request) -> web.StreamResponse:
        if self._closing:
            return _stops()
        hub = self.server.hub
        sub = hub.subscribe_agent()
        log.info("Agent stream opened by %s", request.remote)
        try:
            return await self._stream(request, sub, None)
        finally:
            hub.unsubscribe(sub)
            log.info("Agent stream closed: %s", request.remote)

    async def _stream(self, request: web.Request, sub: Subscriber, session_id: str | None) -> web.StreamResponse:
        """Write the events of a stream until the hub ends it or the client leaves.

        The server sends no heartbeat. Thus it looks at the connection when no event comes.
        A stream of a client that left must end: it keeps the Claude Code process of the session open.
        """
        response = web.StreamResponse(headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })
        self._streams.add(sub)
        try:
            await response.prepare(request)
            while True:
                try:
                    # A timeout cancels only the wait. The queue keeps each event.
                    item = await asyncio.wait_for(sub.get(), DISCONNECT_CHECK_S)
                except TimeoutError:
                    # aiohttp does not cancel a handler when the client leaves. Without a write, look at the transport.
                    transport = request.transport
                    if transport is None or transport.is_closing():
                        break
                    continue
                if item is None:
                    break
                event, body = item
                await response.write(sse.encode(event, body))
                if event == "reply" and session_id is not None:
                    self.server.hub.mark_sent(session_id, body)
        except ConnectionError:
            pass    # the client left
        finally:
            self._streams.discard(sub)
        return response

    # --- configuration --------------------------------------------------------------

    async def config_all(self, request: web.Request) -> web.Response:
        values: list[JsonValue] = [{"key": k, "value": v} for k, v in self.server.config.items()]
        return _json("ConfigValues", {"values": values})

    def _leaf(self, key: str) -> JsonValue:
        leaves = dict(self.server.config.items())
        if key not in leaves:
            raise KeyError(key)
        return leaves[key]

    async def config_get(self, request: web.Request) -> web.Response:
        key = request.match_info["key"]
        try:
            value = self._leaf(key)
        except KeyError:
            return _error(404, "not_found", f"no configuration key {key}")
        return _json("ConfigValue", {"key": key, "value": value})

    async def config_put(self, request: web.Request) -> web.Response:
        key = request.match_info["key"]
        try:
            self._leaf(key)
        except KeyError:
            return _error(404, "not_found", f"no configuration key {key}")
        try:
            body = await self._body(request, "ConfigSetRequest")
            value = await self.server.set_config(key, body["value"])
        except (ValueError, messages.MessageError, cfg.ConfigError) as exc:
            return _error(400, "bad_request", str(exc))
        applied = "at_restart" if self.server.applies_at_restart(key) else "now"
        log.info("Configuration %s = %r (%s)", key, value, applied)
        return _json("ConfigSetResult", {"key": key, "value": value, "applied": applied})
