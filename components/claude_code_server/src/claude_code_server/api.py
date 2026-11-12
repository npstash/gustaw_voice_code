"""The HTTPS API of the server (DESIGN.md, section 6.1)."""
from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
from collections.abc import Awaitable, Callable
from typing import Protocol

from aiohttp import web

from voice_code_common import config as cfg
from voice_code_common import logs, messages, sse
from voice_code_common.jsontypes import JsonObject, JsonValue

from .hub import EventHub
from .session import Busy

log = logs.get("api")
KEEP_ALIVE_S = 15.0


def _json(name: str, body: JsonObject, status: int = 200) -> web.Response:
    messages.validate(name, body)
    return web.json_response(body, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


def _error(status: int, error: str, message: str) -> web.Response:
    response = _json("ErrorResponse", {"error": error, "message": message}, status)
    if status == 401:
        response.headers["WWW-Authenticate"] = 'Basic realm="voice-code"'
    return response


def _credentials_match(header: str | None, user: str, password: str) -> bool:
    if not header or not header.startswith("Basic "):
        return False
    try:
        given = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return False
    given_user, sep, given_password = given.partition(":")
    ok_user = hmac.compare_digest(given_user.encode(), user.encode())
    ok_password = hmac.compare_digest(given_password.encode(), password.encode())
    return bool(sep) and ok_user and ok_password


class SessionPort(Protocol):
    """What the routes use of the Claude session."""

    @property
    def state(self) -> str: ...

    async def start(self) -> str: ...

    async def stop(self) -> str: ...

    async def restart(self) -> str: ...

    async def run_command(self, command_id: str, text: str, mode: str = "text") -> str: ...


class ConfigPort(Protocol):
    """What the routes use of the configuration."""

    def items(self) -> list[tuple[str, JsonValue]]: ...


class ServerPort(Protocol):
    """What the routes use of the server. The class Server implements it."""

    @property
    def hub(self) -> EventHub: ...

    @property
    def session(self) -> SessionPort: ...

    @property
    def config(self) -> ConfigPort: ...

    def status(self) -> JsonObject: ...

    def applies_at_restart(self, key: str) -> bool: ...

    async def set_config(self, key: str, value: JsonValue) -> JsonValue: ...

    def request_exit(self, code: int) -> None: ...


def _text(body: JsonObject, key: str, default: str | None = None) -> str:
    value = body.get(key, default)
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value


class Api:
    """The routes. ``server`` gives the session, the hub, the configuration and the facts."""

    def __init__(self, server: ServerPort, user: str, password: str):
        self.server = server
        self.user = user
        self.password = password

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._auth])
        app.add_routes([
            web.post("/commands", self.post_command),
            web.get("/events", self.events),
            web.get("/status", self.status),
            web.post("/session/start", self.session_start),
            web.post("/session/stop", self.session_stop),
            web.post("/session/restart", self.session_restart),
            web.post("/server/restart", self.server_restart),
            web.get("/config", self.config_all),
            web.get("/config/{key}", self.config_get),
            web.put("/config/{key}", self.config_put),
        ])
        return app

    @web.middleware
    async def _auth(self, request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
        if not _credentials_match(request.headers.get("Authorization"), self.user, self.password):
            log.warning("Authentication failed: %s %s from %s", request.method, request.path, request.remote)
            return _error(401, "unauthorized", "authentication failed")
        log.debug("%s %s from %s", request.method, request.path, request.remote)
        try:
            return await handler(request)
        except web.HTTPNotFound:
            return _error(404, "not_found", f"no such path: {request.path}")
        except web.HTTPMethodNotAllowed:
            return _error(404, "not_found", f"no such operation: {request.method} {request.path}")

    async def _body(self, request: web.Request, name: str) -> JsonObject:
        try:
            body: JsonObject = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("the body is not JSON") from None
        messages.validate(name, body)
        return body

    # --- commands ---------------------------------------------------------------

    async def post_command(self, request: web.Request) -> web.Response:
        try:
            body = await self._body(request, "CommandRequest")
        except (ValueError, messages.MessageError) as exc:
            return _error(400, "bad_request", str(exc))
        try:
            result = await self.server.session.run_command(_text(body, "id"), _text(body, "text"), _text(body, "mode", "text"))
        except Busy as exc:
            return _error(409, "busy", str(exc))
        return _json("CommandAccepted", {"id": _text(body, "id"), "status": result}, 202)

    # --- events -----------------------------------------------------------------

    async def events(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })
        await response.prepare(request)
        hub = self.server.hub
        sub = hub.subscribe()
        log.info("Client connected to the event stream: %s (%d clients)", request.remote, hub.client_count)
        try:
            while True:
                try:
                    event, body = await asyncio.wait_for(sub.queue.get(), KEEP_ALIVE_S)
                except asyncio.TimeoutError:
                    await response.write(sse.COMMENT)
                    continue
                await response.write(sse.encode(event, body))
                if event == "reply":
                    hub.mark_sent(body)
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            hub.unsubscribe(sub)
            log.info("Client left the event stream: %s", request.remote)
        return response

    # --- status and lifecycle -------------------------------------------------------

    async def status(self, request: web.Request) -> web.Response:
        return _json("ServerStatus", self.server.status())

    async def session_start(self, request: web.Request) -> web.Response:
        try:
            state = await self.server.session.start()
        except Exception as exc:  # noqa: BLE001
            log.error("Start Claude failed: %s", exc)
            state = self.server.session.state
        return _json("SessionResult", {"session_state": state})

    async def session_stop(self, request: web.Request) -> web.Response:
        return _json("SessionResult", {"session_state": await self.server.session.stop()})

    async def session_restart(self, request: web.Request) -> web.Response:
        try:
            state = await self.server.session.restart()
        except Exception as exc:  # noqa: BLE001
            log.error("Restart Claude failed: %s", exc)
            state = self.server.session.state
        return _json("SessionResult", {"session_state": state})

    async def server_restart(self, request: web.Request) -> web.Response:
        log.info("Restart server requested by %s", request.remote)
        asyncio.get_running_loop().call_later(0.5, self.server.request_exit, 3)
        return _json("RestartResult", {"status": "restarting"})

    # --- configuration -------------------------------------------------------------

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
