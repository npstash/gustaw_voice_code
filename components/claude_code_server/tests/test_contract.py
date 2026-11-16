"""Contract test (decision E3): the real ``agent_api`` provider of the Agent Broker against the server app.

The provider comes from the Agent Broker folder that ``dependencies.txt`` finds. The server runs with
a fake Claude SDK client and a fake session store. The provider checks each answer against the schema,
so a deviation of the server from the agent API fails here.
"""
from __future__ import annotations

import asyncio
import importlib
import sys
import uuid
from collections.abc import AsyncIterator, Coroutine
from pathlib import Path
from typing import Protocol

import pytest
from claude_agent_sdk import Message

from claude_code_server import workspace as workspace_module
from fake_sdk import Behaviour, FakeClient, init, result
from helpers import Harness
from voice_code_common import dependencies
from voice_code_common.jsontypes import JsonObject, JsonValue

BROKER_PACKAGES = (("components/client/src", "agent_broker_client"),
                   ("components/broker_service/src", "agent_broker_service"))


class UpstreamStream(Protocol):
    """The stream object of the provider (``provider.UpstreamStream`` of the broker)."""

    def events(self) -> AsyncIterator[tuple[str, JsonObject]]: ...

    async def close(self) -> None: ...


class Provider(Protocol):
    """The methods of ``provider.AgentProvider`` that the test uses. The broker has no type information for mypy."""

    async def close(self) -> None: ...
    async def status(self) -> JsonObject: ...
    async def get_config(self) -> JsonObject: ...
    async def get_config_value(self, key: str) -> JsonObject: ...
    async def set_config(self, key: str, value: JsonValue) -> JsonObject: ...
    async def create_session(self, request: JsonObject) -> JsonObject: ...
    async def list_sessions(self) -> list[JsonObject]: ...
    async def get_session(self, session_id: str) -> JsonObject: ...
    async def delete_session(self, session_id: str) -> None: ...
    async def send_command(self, session_id: str, request: JsonObject) -> JsonObject: ...
    async def interrupt(self, session_id: str) -> JsonObject: ...
    async def open_session_stream(self, session_id: str) -> UpstreamStream: ...
    async def open_agent_stream(self) -> UpstreamStream: ...


class ProviderFactory(Protocol):
    """The constructor of ``AgentApiProvider``: the agent name, the URL and the request timeout in seconds."""

    def __call__(self, agent: str, url: str, request_timeout: float) -> Provider: ...


def _broker_modules() -> tuple[ProviderFactory, type[Exception]]:
    """Load ``AgentApiProvider`` and ``AgentError`` from the Agent Broker folder. Fail with a hint if it is missing."""
    try:
        broker = dependencies.find("gustaw_agent_broker", Path(__file__).resolve().parents[1])
        for folder, _ in BROKER_PACKAGES:
            if not (broker / folder).is_dir():
                raise dependencies.DependencyError(f"{broker / folder} is missing")
            if str(broker / folder) not in sys.path:
                sys.path.append(str(broker / folder))
        provider = importlib.import_module("agent_broker_service.agent_api").AgentApiProvider
        error = importlib.import_module("agent_broker_service.errors").AgentError
    except (dependencies.DependencyError, ImportError) as exc:
        pytest.fail(f"the Agent Broker or one of its imports is missing; run setup.sh: {exc}")
    return provider, error


AgentApiProvider, AgentError = _broker_modules()


def run[T](coro: Coroutine[object, object, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def own_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The pytest folders are in the real clone. A fake clone lets the tests use a workspace root.
    monkeypatch.setattr(workspace_module, "OWN_CLONE", tmp_path / "server-clone")


def error_of(exc: Exception) -> tuple[int, str]:
    """The status and the error code of an ``AgentError``."""
    status = getattr(exc, "status", None)
    body = getattr(exc, "body", None)
    if not isinstance(status, int) or not isinstance(body, dict) or not isinstance(body.get("error"), str):
        raise AssertionError(f"no AgentError: {exc!r}")
    return status, str(body["error"])


def respond(client: FakeClient, prompt: str) -> list[Message]:
    return [init(client.session_id), result(client.session_id, f"answer to {prompt}")]


def command_request(text: str, command_id: str | None = None) -> JsonObject:
    return {"id": command_id or str(uuid.uuid4()), "text": text, "mode": "text"}


async def refused(call: Coroutine[object, object, object]) -> tuple[int, str]:
    try:
        await call
    except AgentError as exc:
        return error_of(exc)
    raise AssertionError("the call was not refused")


def test_status_and_config(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with Harness(tmp_path) as h:
            provider = AgentApiProvider("claude", h.url, 5)
            try:
                status = await provider.status()
                assert status["open_sessions"] == 0
                values = await provider.get_config()
                assert "values" in values
                assert (await provider.get_config_value("listen.port"))["key"] == "listen.port"
                applied = await provider.set_config("server.session_close_grace_s", 30)
                assert applied["applied"] == "now"
                assert (await provider.get_config_value("server.session_close_grace_s"))["value"] == 30
                assert (await refused(provider.set_config("server.session_close_grace_s", "x")))[0] == 400
                assert (await refused(provider.get_config_value("none.none")))[0] == 404
            finally:
                await provider.close()
    run(scenario())


def test_session_commands_and_stream(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = respond

    async def scenario() -> None:
        async with Harness(tmp_path, behaviour) as h:
            provider = AgentApiProvider("claude", h.url, 5)
            try:
                created = await provider.create_session({"client": "voice_code", "workspace": "x", "force": True})
                sid = str(created["id"])
                assert created["state"] == "idle" and created["client"] == "voice_code"
                assert [s["id"] for s in await provider.list_sessions()] == [sid]
                assert (await provider.get_session(sid))["id"] == sid
                # Session stream through the provider: the state comes first, then the reply.
                stream = await provider.open_session_stream(sid)
                events: list[tuple[str, JsonObject]] = []

                async def read() -> None:
                    async for event in stream.events():
                        events.append(event)

                reader = asyncio.create_task(read())
                for _ in range(500):
                    if events:
                        break
                    await asyncio.sleep(0.01)
                assert events[0][0] == "state" and events[0][1]["session"] == sid
                command_id = str(uuid.uuid4())
                accepted = await provider.send_command(sid, command_request("hello", command_id))
                assert accepted["id"] == command_id
                for _ in range(500):
                    if any(name == "reply" for name, _ in events):
                        break
                    await asyncio.sleep(0.01)
                replies = [body for name, body in events if name == "reply"]
                assert replies and replies[0]["message"] == "answer to hello" and replies[0]["session"] == sid
                assert all("agent" not in body for _, body in events)
                await h.idle(sid)
                # the ID of the last command again: no second run
                again = await provider.send_command(sid, command_request("hello", command_id))
                assert again == {"id": command_id, "status": "duplicate"}
                # interrupt with no running command: no action, the current state (decision B5)
                assert (await provider.interrupt(sid))["session_state"] == "idle"
                await provider.delete_session(sid)
                await asyncio.wait_for(reader, 5)        # the delete ends the stream
                assert (await refused(provider.get_session(sid)))[0] == 404
            finally:
                await provider.close()
    run(scenario())


def test_command_conflict(tmp_path: Path) -> None:
    behaviour = Behaviour()

    def slow(client: FakeClient, prompt: str) -> list[Message]:
        return [init(client.session_id)]       # no result: the command keeps running

    behaviour.answer = slow

    async def scenario() -> None:
        async with Harness(tmp_path, behaviour) as h:
            provider = AgentApiProvider("claude", h.url, 5)
            try:
                sid = str((await provider.create_session({"client": "c", "workspace": "x", "force": True}))["id"])
                first = command_request("one")
                await provider.send_command(sid, first)
                other = command_request("two")
                assert await refused(provider.send_command(sid, other)) == (409, "busy")
                assert (await provider.interrupt(sid))["session_state"] == "working"   # the state at the call
                await h.idle(sid)                                                       # the command stops
                assert (await provider.send_command(sid, other))["status"] == "accepted"
            finally:
                await provider.close()
    run(scenario())


def test_not_found_and_workspace_not_found(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with Harness(tmp_path) as h:
            provider = AgentApiProvider("claude", h.url, 5)
            try:
                missing = str(uuid.uuid4())
                assert (await refused(provider.get_session(missing)))[0] == 404
                assert (await refused(provider.delete_session(missing)))[0] == 404
                assert (await refused(provider.interrupt(missing)))[0] == 404
                command = command_request("x")
                assert (await refused(provider.send_command(missing, command)))[0] == 404
                assert (await refused(provider.open_session_stream(missing)))[0] == 404
                assert await refused(provider.create_session({"client": "c", "workspace": "none"})) == \
                    (404, "workspace_not_found")
                nested: JsonObject = {"client": "c", "workspace": "a/b", "force": True}
                assert await refused(provider.create_session(nested)) == (400, "bad_request")
            finally:
                await provider.close()
    run(scenario())


def test_agent_stream_ends_with_the_stop_notice(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with Harness(tmp_path) as h:
            provider = AgentApiProvider("claude", h.url, 5)
            try:
                agent = await provider.open_agent_stream()
                stopping = asyncio.create_task(h.stop())
                names = [(name, body.get("text")) async for name, body in agent.events()]
                await stopping
                assert ("notice", "Claude server stops.") in names
            finally:
                await provider.close()
    run(scenario())
