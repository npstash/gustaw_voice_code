"""A fake Claude server that follows the message schemas (DESIGN.md, section 8.2; README.md, "Tests").

It checks each request and each answer against the schemas. Each command
gets the events that ``script`` gives for its text.
"""
from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
from pathlib import Path

from aiohttp import web

from voice_code_common import certtool, messages, sse, tls
from voice_code_common.jsontypes import JsonObject, JsonValue, text_of

USER, PASSWORD = "voice", "secret password"

Script = Callable[[str, str, str], list[tuple[str, JsonObject]]]


def default_script(command_id: str, text: str, mode: str) -> list[tuple[str, JsonObject]]:
    return [
        ("status", {"kind": "activity", "text": f"working on {text}"}),
        ("reply", {"command_id": command_id, "message": f"Done: {text}", "language": "en"}),
    ]


class FakeServer:
    def __init__(self, tmp_path: Path, script: Script = default_script):
        cert_pem, key_pem = certtool.make_key_pair(days=2)
        self.cert = tmp_path / "server.crt"
        self.cert.write_bytes(cert_pem)
        self.ssl = tls.server_context(self.cert, key_pem, tmp_path / "tls")
        self.script = script
        self.state = "idle"
        self.commands: list[JsonObject] = []
        self.last_id: str | None = None
        self.queues: list[asyncio.Queue[tuple[str, JsonObject]]] = []
        self.config: dict[str, JsonValue] = {"server.reply_replay_s": 600, "listen.port": 38443, "logging.levels.api": "INFO"}
        self.drop_next_answers = 0
        self.port: int | None = None
        self._runner: web.AppRunner | None = None

    @property
    def url(self) -> str:
        return f"https://127.0.0.1:{self.port}"

    def publish(self, event: str, body: JsonObject) -> None:
        messages.validate_event(event, body)
        if event == "state":
            self.state = text_of(body, "state")
        for queue in self.queues:
            queue.put_nowait((event, body))

    @web.middleware
    async def _auth(self, request: web.Request,
                    handler: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> web.StreamResponse:
        expected = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        if request.headers.get("Authorization") != expected:
            return web.json_response(messages.error_body("unauthorized", "no"), status=401)
        return await handler(request)

    def _answer(self, name: str, body: JsonObject, status: int = 200) -> web.Response:
        messages.validate(name, body)
        return web.json_response(body, status=status)

    async def commands_post(self, request: web.Request) -> web.StreamResponse:
        body: JsonObject = await request.json()
        try:
            messages.validate("CommandRequest", body)
        except messages.MessageError as exc:
            return self._answer("ErrorResponse", {"error": "bad_request", "message": str(exc)}, 400)
        self.commands.append(body)
        command_id = text_of(body, "id")
        if command_id == self.last_id:
            return self._answer("CommandAccepted", {"id": command_id, "status": "duplicate"}, 202)
        if self.state != "idle":
            return self._answer("ErrorResponse", {"error": "busy", "message": self.state}, 409)
        self.last_id = command_id
        self.publish("state", {"state": "working"})

        async def play() -> None:
            await asyncio.sleep(0.02)
            for event, event_body in self.script(command_id, text_of(body, "text"), text_of(body, "mode", "text")):
                self.publish(event, event_body)
                await asyncio.sleep(0.01)
            self.publish("state", {"state": "idle"})

        asyncio.get_running_loop().create_task(play())
        if self.drop_next_answers > 0:
            self.drop_next_answers -= 1
            if request.transport is not None:
                request.transport.close()       # the client gets no answer
            return web.Response(status=202)
        return self._answer("CommandAccepted", {"id": command_id, "status": "accepted"}, 202)

    async def events(self, request: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        queue: asyncio.Queue[tuple[str, JsonObject]] = asyncio.Queue()
        queue.put_nowait(("state", {"state": self.state}))
        self.queues.append(queue)
        try:
            while True:
                event, body = await queue.get()
                if event == "_close":
                    break
                await response.write(sse.encode(event, body))
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            if queue in self.queues:
                self.queues.remove(queue)
        return response

    def break_streams(self) -> None:
        for queue in list(self.queues):
            queue.put_nowait(("_close", {}))

    async def status(self, request: web.Request) -> web.StreamResponse:
        return self._answer("ServerStatus", {
            "uptime_s": 5, "git_commit": "0123456789ab", "session_state": self.state,
            "session_id": "11111111-1111-4111-8111-111111111111", "current_command": None, "language": "en"})

    async def session(self, request: web.Request) -> web.StreamResponse:
        action = request.match_info["action"]
        if action == "stop":
            self.publish("state", {"state": "stopped"})
        else:
            self.publish("state", {"state": "idle"})
        return self._answer("SessionResult", {"session_state": self.state})

    async def restart(self, request: web.Request) -> web.StreamResponse:
        return self._answer("RestartResult", {"status": "restarting"})

    async def config_all(self, request: web.Request) -> web.StreamResponse:
        return self._answer("ConfigValues", {"values": [{"key": k, "value": v} for k, v in self.config.items()]})

    async def config_get(self, request: web.Request) -> web.StreamResponse:
        key = request.match_info["key"]
        if key not in self.config:
            return self._answer("ErrorResponse", {"error": "not_found", "message": key}, 404)
        return self._answer("ConfigValue", {"key": key, "value": self.config[key]})

    async def config_put(self, request: web.Request) -> web.StreamResponse:
        key = request.match_info["key"]
        body: JsonObject = await request.json()
        messages.validate("ConfigSetRequest", body)
        if key not in self.config:
            return self._answer("ErrorResponse", {"error": "not_found", "message": key}, 404)
        if type(body["value"]) is not type(self.config[key]):
            return self._answer("ErrorResponse", {"error": "bad_request", "message": "wrong type"}, 400)
        self.config[key] = body["value"]
        applied = "at_restart" if key.startswith("listen.") else "now"
        return self._answer("ConfigSetResult", {"key": key, "value": body["value"], "applied": applied})

    async def start(self) -> None:
        app = web.Application(middlewares=[self._auth])
        app.add_routes([
            web.post("/commands", self.commands_post),
            web.get("/events", self.events),
            web.get("/status", self.status),
            web.post("/session/{action}", self.session),
            web.post("/server/restart", self.restart),
            web.get("/config", self.config_all),
            web.get("/config/{key}", self.config_get),
            web.put("/config/{key}", self.config_put),
        ])
        self._runner = web.AppRunner(app, shutdown_timeout=1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", self.port or 0, ssl_context=self.ssl)
        await site.start()
        self.port = self._runner.addresses[0][1]

    async def stop(self) -> None:
        self.break_streams()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
