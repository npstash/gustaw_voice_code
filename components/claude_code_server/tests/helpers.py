"""A test server. The fake Claude Agent SDK client is in fake_sdk."""
from __future__ import annotations

import asyncio
import base64
import json
import uuid
from pathlib import Path
from collections.abc import AsyncIterator, Callable, Iterable

import aiohttp
from fake_sdk import Behaviour, FakeClient, init, result, text, tool  # noqa: F401 - names of the tests
from claude_code_server import settings
from claude_code_server.app import Server
from claude_code_server.language import Detect
from voice_code_common import certtool, config as cfg, sse, tls
from voice_code_common.jsontypes import JsonObject, JsonValue
from voice_code_common.vault import FakeSecrets

CONFIG = """\
listen:
  host: 127.0.0.1
  port: 0
  cert_file: {cert}
server:
  reply_replay_s: 600
claude:
  repo_path: "{repo}"
  git_credentials: {{entry: "GitHub test 01", key: token}}
  permission_mode: auto
  model: opus
  effort: medium
  voice_mode_prefix: "[Voice mode] This command was spoken. The reply will be spoken."
  silence_restart_s: 3600
language:
  supported: [en, pl]
  default: en
  threshold: 0.70
watchdog:
  heartbeat_s: 60
  claude_restart_backoff_s: [1, 5, 30]
  claude_max_restarts: 3
logging:
  levels:
    api: INFO
    claude_session: INFO
    watchdog: INFO
credentials:
  vault: vault-voice_code
  secrets:
    api_user: {{entry: "Voice Code server API 01", key: username}}
    api_password: {{entry: "Voice Code server API 01", key: password}}
    claude_code_token: {{entry: "Claude Code voice_code 01", key: token}}
    tls_private_key: {{entry: "Voice Code server TLS 01", key: private_key}}
"""

def field(body: JsonObject, key: str) -> str:
    """A text field of a message body."""
    value = body[key]
    assert isinstance(value, str), f"{key} is no string"
    return value


Event = tuple[str, JsonObject]        # an event of the stream: (type, body)
Reply = tuple[int, JsonObject]        # an answer of the API: (status, body)

USER, PASSWORD = "voice", "secret password"


def fake_detector(languages: Iterable[str]) -> Detect:
    def detect(value: str) -> tuple[str, float] | None:
        if any(ch in value for ch in "ąćęłńóśźż"):
            return "pl", 0.95
        if value.startswith("??"):
            return "pl", 0.30
        return "en", 0.9
    return detect


class Harness:
    """A running server with a fake Claude, a TLS context and a client session."""

    def __init__(self, tmp_path: Path, behaviour: Behaviour | None = None, **config_changes: JsonValue):
        self.tmp = tmp_path
        self.behaviour = behaviour or Behaviour()
        repo = tmp_path / "work-repo"
        (repo / ".git").mkdir(parents=True, exist_ok=True)
        cert_pem, key_pem = certtool.make_key_pair(days=2)
        self.cert = tmp_path / "server.crt"
        self.cert.write_bytes(cert_pem)
        conf_file = tmp_path / "config.yaml"
        conf_file.write_text(CONFIG.format(cert=self.cert.as_posix(), repo=repo.as_posix()), encoding="utf-8")
        self.config = settings.load(conf_file, None)
        for key, value in config_changes.items():
            self.config.set(key.replace("__", "."), value)
        self.secrets = FakeSecrets({"api_user": USER, "api_password": PASSWORD,
                                    "claude_code_token": "oauth-token", "tls_private_key": key_pem})
        self.ssl_server = tls.server_context(self.cert, key_pem, tmp_path / "tls")
        self.ssl_client = tls.client_context(self.cert)
        self.server = Server(self.config, self.secrets, self.ssl_server, state_dir=tmp_path / "state",
                             client_factory=lambda options: FakeClient(options, self.behaviour),
                             detector_factory=fake_detector,
                             sleep=lambda d: asyncio.sleep(min(d, 0.01)),
                             vault_home=lambda: tmp_path / "vault-home")
        self.events: list[Event] = []
        self._task: asyncio.Task[int] | None = None
        self._sse_task: asyncio.Task[None] | None = None
        self.http: aiohttp.ClientSession | None = None

    @property
    def url(self) -> str:
        return f"https://127.0.0.1:{self.server.port}"

    def auth(self, user: str = USER, password: str = PASSWORD) -> dict[str, str]:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        return {"Authorization": f"Basic {token}"}

    async def __aenter__(self) -> "Harness":
        self._task = asyncio.create_task(self.server.run())
        for _ in range(500):
            if self.server.port and self.server.session.state != "stopped":
                break
            await asyncio.sleep(0.01)
        self.http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self.ssl_client))
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.disconnect_events()
        if self.http:
            await self.http.close()
        self.server.request_exit(0)
        if self._task:
            await asyncio.wait_for(self._task, 10)

    async def connect_events(self) -> None:
        ready = asyncio.Event()

        async def reader() -> None:
            assert self.http is not None
            async with self.http.get(self.url + "/events", headers=self.auth(),
                                     timeout=aiohttp.ClientTimeout(total=None)) as resp:
                ready.set()
                async for name, body in sse.read_events(resp.content):
                    assert isinstance(body, dict)
                    self.events.append((name, body))

        self._sse_task = asyncio.create_task(reader())
        await asyncio.wait_for(ready.wait(), 5)
        await self.wait_for(lambda e: e[0] == "state")

    async def disconnect_events(self) -> None:
        if self._sse_task:
            self._sse_task.cancel()
            try:
                await self._sse_task
            except (asyncio.CancelledError, Exception):
                pass
            self._sse_task = None

    async def wait_for(self, check: Callable[[Event], bool], timeout: float = 5.0,
                       start: int = 0) -> Event:
        for _ in range(int(timeout / 0.01)):
            for event in self.events[start:]:
                if check(event):
                    return event
            await asyncio.sleep(0.01)
        raise AssertionError(f"no matching event; events: {self.events}")

    async def call(self, method: str, path: str, body: JsonValue = None,
                   headers: dict[str, str] | None = None) -> Reply:
        assert self.http is not None
        async with self.http.request(method, self.url + path, headers=headers if headers is not None else self.auth(),
                                     data=None if body is None else json.dumps(body)) as resp:
            data = await resp.json()
            assert isinstance(data, dict)
            return resp.status, data

    async def command(self, text_value: str, mode: str = "voice",
                      command_id: str | None = None) -> tuple[str, int, JsonObject]:
        command_id = command_id or str(uuid.uuid4())
        status, body = await self.call("POST", "/commands", {"id": command_id, "text": text_value, "mode": mode})
        return command_id, status, body
