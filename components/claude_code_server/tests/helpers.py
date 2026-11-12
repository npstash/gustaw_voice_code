"""A fake Claude Agent SDK client and a test server."""
from __future__ import annotations

import asyncio
import base64
import json
import uuid
from pathlib import Path
from collections.abc import AsyncIterator, Callable, Iterable

import aiohttp
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    Message,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolUseBlock,
)

from claude_agent_sdk.types import AssistantMessageError
from claude_code_server import settings
from claude_code_server.app import Server
from claude_code_server.language import Detect
from voice_code_common import certtool, config as cfg, sse, tls
from voice_code_common.jsontypes import JsonObject, JsonValue
from voice_code_common.vault import FakeSecrets

END = object()


def init(session_id: str) -> SystemMessage:
    return SystemMessage("init", {"type": "system", "subtype": "init", "session_id": session_id})


def result(session_id: str, text: str | None = "done", *, error: bool = False, subtype: str = "success",
           terminal: str | None = "completed", errors: list[str] | None = None) -> ResultMessage:
    return ResultMessage(subtype=subtype, duration_ms=1, duration_api_ms=1, is_error=error, num_turns=1,
                         session_id=session_id, result=text, terminal_reason=terminal, errors=errors)


def thinking(session_id: str, text: str) -> list[StreamEvent]:
    return [
        StreamEvent("u1", session_id, {"type": "content_block_start", "index": 0,
                                       "content_block": {"type": "thinking", "thinking": ""}}),
        StreamEvent("u2", session_id, {"type": "content_block_delta", "index": 0,
                                       "delta": {"type": "thinking_delta", "thinking": text}}),
        StreamEvent("u3", session_id, {"type": "content_block_stop", "index": 0}),
    ]


def tool(session_id: str, name: str, data: JsonObject) -> AssistantMessage:
    return AssistantMessage([ToolUseBlock("t1", name, data)], "model", session_id=session_id)


def text(session_id: str, value: str, error: AssistantMessageError | None = None) -> AssistantMessage:
    return AssistantMessage([TextBlock(value)], "model", session_id=session_id, error=error)


class Behaviour:
    """What the fake Claude does. Override ``answer`` in a test."""

    def __init__(self) -> None:
        self.connect_errors: list[Exception] = []   # one error for each connect, in order
        self.session_ids: list[str] = []
        self.clients: list["FakeClient"] = []
        self.unknown_sessions: set[str] = set()
        # A test replaces ``answer``: it gives the messages that Claude sends for a prompt.
        self.answer: Callable[[FakeClient, str], list[Message]] = self.default_answer
        # The slash commands that get_server_info reports, in the format of Claude Code.
        self.commands: list[JsonValue] = [{"name": "compact"}, {"name": "model"}, {"name": "effort"},
                                     {"name": "clear", "aliases": ["reset", "new"]}]

    def new_session_id(self, resume: str | None) -> str:
        if resume and resume not in self.unknown_sessions:
            return resume
        sid = str(uuid.uuid4())
        self.session_ids.append(sid)
        return sid

    def default_answer(self, client: "FakeClient", prompt: str) -> list[Message]:
        sid = client.session_id
        return [init(sid), *thinking(sid, "Let me look at the configuration file now please"),
                tool(sid, "Edit", {"file_path": "C:/repo/config.yaml"}),
                text(sid, "All good."), result(sid, "All good. The file is fixed.")]


class FakeClient:
    def __init__(self, options: ClaudeAgentOptions, behaviour: Behaviour):
        self.options = options
        self.behaviour = behaviour
        self.queue: asyncio.Queue[Message | BaseException | object] = asyncio.Queue()
        self.prompts: list[str] = []
        self.connected = False
        self.disconnected = False
        self.interrupted = False
        self.session_id: str = ""
        self.models: list[str | None] = []
        behaviour.clients.append(self)

    async def connect(self) -> None:
        if self.behaviour.connect_errors:
            error = self.behaviour.connect_errors.pop(0)
            if error is not None:
                raise error
        if self.options.resume and self.options.resume in self.behaviour.unknown_sessions:
            # The CLI starts, then ends: the session is not known.
            self.queue.put_nowait(RuntimeError("No conversation found with session ID"))
        self.session_id = self.behaviour.new_session_id(self.options.resume)
        self.connected = True

    async def query(self, prompt: str) -> None:
        self.prompts.append(prompt)
        for message in self.behaviour.answer(self, prompt):
            self.queue.put_nowait(message)

    async def set_model(self, model: str | None = None) -> None:
        self.models.append(model)

    async def get_server_info(self) -> dict[str, JsonValue]:
        return {"commands": self.behaviour.commands}

    async def receive_messages(self) -> AsyncIterator[Message]:
        while True:
            item = await self.queue.get()
            if item is END:
                return
            if isinstance(item, BaseException):
                raise item
            assert isinstance(item, Message)
            yield item

    async def interrupt(self) -> None:
        self.interrupted = True
        self.queue.put_nowait(result(self.session_id, None, error=True, subtype="error_during_execution",
                                     terminal="aborted_streaming"))

    async def disconnect(self) -> None:
        self.disconnected = True

    def crash(self, reason: str = "process ended") -> None:
        self.queue.put_nowait(RuntimeError(reason))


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
