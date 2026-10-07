"""A fake Claude server that follows the message schemas (DESIGN.md, sections 12.7 and 20.10).

It checks each request and each answer against the schemas. Each command
gets the events that ``script`` gives for its text.
"""
from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aiohttp import web

from voice_code_common import certtool, messages, sse, tls

USER, PASSWORD = "voice", "secret password"

Script = Callable[[str, str, str], list[tuple[str, dict]]]


def default_script(command_id: str, text: str, mode: str) -> list[tuple[str, dict]]:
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
        self.commands: list[dict] = []
        self.last_id: str | None = None
        self.queues: list[asyncio.Queue] = []
        self.config = {"server.reply_replay_s": 600, "listen.port": 38443, "logging.levels.api": "INFO"}
        self.drop_next_answers = 0
        self.port: int | None = None
        self._runner: web.AppRunner | None = None

    @property
    def url(self) -> str:
        return f"https://127.0.0.1:{self.port}"

    def publish(self, event: str, body: dict) -> None:
        messages.validate_event(event, body)
        if event == "state":
            self.state = body["state"]
        for queue in self.queues:
            queue.put_nowait((event, body))

    @web.middleware
    async def _auth(self, request, handler):
        expected = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        if request.headers.get("Authorization") != expected:
            return web.json_response(messages.error_body("unauthorized", "no"), status=401)
        return await handler(request)

    def _answer(self, name: str, body: dict, status: int = 200) -> web.Response:
        messages.validate(name, body)
        return web.json_response(body, status=status)

    async def commands_post(self, request):
        body = await request.json()
        try:
            messages.validate("CommandRequest", body)
        except messages.MessageError as exc:
            return self._answer("ErrorResponse", {"error": "bad_request", "message": str(exc)}, 400)
        self.commands.append(body)
        if body["id"] == self.last_id:
            return self._answer("CommandAccepted", {"id": body["id"], "status": "duplicate"}, 202)
        if self.state != "idle":
            return self._answer("ErrorResponse", {"error": "busy", "message": self.state}, 409)
        self.last_id = body["id"]
        self.publish("state", {"state": "working"})

        async def play():
            await asyncio.sleep(0.02)
            for event, event_body in self.script(body["id"], body["text"], body.get("mode", "text")):
                self.publish(event, event_body)
                await asyncio.sleep(0.01)
            self.publish("state", {"state": "idle"})

        asyncio.get_running_loop().create_task(play())
        if self.drop_next_answers > 0:
            self.drop_next_answers -= 1
            request.transport.close()       # the client gets no answer
            return web.Response(status=202)
        return self._answer("CommandAccepted", {"id": body["id"], "status": "accepted"}, 202)

    async def events(self, request):
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        queue: asyncio.Queue = asyncio.Queue()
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

    async def status(self, request):
        return self._answer("ServerStatus", {
            "uptime_s": 5, "git_commit": "0123456789ab", "session_state": self.state,
            "session_id": "11111111-1111-4111-8111-111111111111", "current_command": None, "language": "en"})

    async def session(self, request):
        action = request.match_info["action"]
        if action == "stop":
            self.publish("state", {"state": "stopped"})
        else:
            self.publish("state", {"state": "idle"})
        return self._answer("SessionResult", {"session_state": self.state})

    async def restart(self, request):
        return self._answer("RestartResult", {"status": "restarting"})

    async def config_all(self, request):
        return self._answer("ConfigValues", {"values": [{"key": k, "value": v} for k, v in self.config.items()]})

    async def config_get(self, request):
        key = request.match_info["key"]
        if key not in self.config:
            return self._answer("ErrorResponse", {"error": "not_found", "message": key}, 404)
        return self._answer("ConfigValue", {"key": key, "value": self.config[key]})

    async def config_put(self, request):
        key = request.match_info["key"]
        body = await request.json()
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
        self.port = site._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self.break_streams()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
