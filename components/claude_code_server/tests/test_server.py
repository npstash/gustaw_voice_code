"""Tests of the agent API: the real aiohttp app on 127.0.0.1 with a fake Claude SDK client and a fake session store."""
from __future__ import annotations

import asyncio
import io
import logging
import os
import signal
import threading
import uuid
from collections.abc import Coroutine, Iterator
from pathlib import Path

import aiohttp
import pytest
from claude_agent_sdk import Message

from claude_code_server import api as api_module
from claude_code_server import app as app_module
from claude_code_server import settings
from claude_code_server import workspace as workspace_module
from claude_code_server.app import LogForwardHandler, serve
from claude_code_server.catalogue import ChatInfo, ChatStoreError, Tag, decode_tag
from claude_code_server.git_credential import answer
from claude_code_server.language import ReplyLanguage
from claude_code_server.session import claude_env, looks_like_auth_failure
from claude_code_server.status import StatusTracker, approval_line, describe_tool
from fake_store import FakeChatStore
from helpers import Behaviour, Event, FakeClient, Harness, Reply, answer_with, field, init, result
from voice_code_common import logs, messages
from voice_code_common.jsontypes import JsonObject, JsonValue


def run[T](coro: Coroutine[object, object, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def own_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The pytest folders are in the real clone. A fake clone lets the tests use a workspace root.
    monkeypatch.setattr(workspace_module, "OWN_CLONE", tmp_path / "server-clone")


@pytest.fixture(autouse=True)
def quiet_logs(tmp_path: Path) -> Iterator[None]:
    # The default of the committed configuration: only ERROR lines go to the agent stream.
    logs.setup({c: "ERROR" for c in settings.COMPONENTS}, tmp_path / "server.log", settings.COMPONENTS)
    yield
    logs.setup({}, None)


def check(name: str, reply: Reply) -> Reply:
    """Check the body of an answer against the schema of the Agent Broker."""
    messages.validate(name, reply[1])
    return reply


def sessions_in(reply: Reply) -> list[JsonObject]:
    items = reply[1]["sessions"]
    if not isinstance(items, list):
        raise AssertionError("sessions is no list")
    return [item for item in items if isinstance(item, dict)]


class FailingStore(FakeChatStore):
    """A session store that fails."""

    async def list_chats(self) -> list[ChatInfo]:
        raise ChatStoreError("the store is broken")


class BrokenStore(FakeChatStore):
    """A session store with an error that the server does not expect."""

    async def list_chats(self) -> list[ChatInfo]:
        raise RuntimeError("not expected")


# --- /status -------------------------------------------------------------------------

def test_status(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, Reply]:
        async with Harness(tmp_path) as h:
            first = check("AgentStatus", await h.call("GET", "/status"))
            sid = await h.create()
            await h.session_stream(sid)
            return first, check("AgentStatus", await h.call("GET", "/status"))

    first, second = run(scenario())
    assert first[0] == 200 and first[1]["open_sessions"] == 0
    assert isinstance(first[1]["uptime_s"], int) and field(first[1], "version")
    assert set(first[1]) == {"uptime_s", "version", "open_sessions"}
    assert second[1]["open_sessions"] == 1


def test_no_tls_and_no_authentication(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, bool]:
        async with Harness(tmp_path) as h:
            plain = await h.call("GET", "/status")       # no Authorization header
            https_failed = False
            async with aiohttp.ClientSession() as http:
                try:
                    async with http.get(h.url.replace("http:", "https:") + "/status", ssl=False):
                        pass
                except aiohttp.ClientError:
                    https_failed = True
            return plain, https_failed

    plain, https_failed = run(scenario())
    assert plain[0] == 200
    assert https_failed


# --- sessions ---------------------------------------------------------------------------

def test_create_get_list_session(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, Reply, Reply, Reply, Path]:
        async with Harness(tmp_path) as h:
            created = check("Session", await h.call("POST", "/sessions", {"client": "voice_code",
                                                                            "workspace": "x", "force": True}))
            other = check("Session", await h.call("POST", "/sessions", {"client": "web", "workspace": "/"}))
            one = check("Session", await h.call("GET", f"/sessions/{field(created[1], 'id')}"))
            listed = check("SessionList", await h.call("GET", "/sessions"))
            return created, other, one, listed, h.root

    created, other, one, listed, root = run(scenario())
    assert created[0] == 201 and other[0] == 201 and one[0] == 200
    body = created[1]
    uuid.UUID(field(body, "id"))
    assert body["agent"] == "claude" and body["client"] == "voice_code" and body["workspace"] == "x"
    assert body["workspace_path"] == str((root / "x").resolve()) and body["state"] == "idle"
    assert body["title"] is None
    assert (root / "x").is_dir()                         # force made the folder
    assert other[1]["workspace"] == "." and other[1]["client"] == "web"
    assert one[1] == body
    assert {item["id"] for item in sessions_in(listed)} == {body["id"], other[1]["id"]}


def test_create_without_force_and_errors(tmp_path: Path) -> None:
    async def scenario() -> dict[str, Reply]:
        async with Harness(tmp_path) as h:
            (h.tmp / "elsewhere").mkdir()
            (h.root / "link").symlink_to(h.tmp / "elsewhere")
            (h.root / "have").mkdir()
            out: dict[str, Reply] = {}
            out["missing"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "nothing"})
            out["force_false"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "nothing",
                                                                    "force": False})
            out["have"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "./have"})
            out["nested"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "a/b", "force": True})
            out["outside"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "../x", "force": True})
            out["symlink"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "link"})
            out["no_client"] = await h.call("POST", "/sessions", {"workspace": "x"})
            out["empty"] = await h.call("POST", "/sessions", {"client": "c", "workspace": ""})
            out["force_type"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "x", "force": "yes"})
            out["extra"] = await h.call("POST", "/sessions", {"client": "c", "workspace": "x", "agent": "claude"})
            out["not_json"] = await h.call("POST", "/sessions", raw="not json")
            out["no_folder"] = await h.call("GET", "/sessions")
            return out

    out = run(scenario())
    assert out["missing"][0] == 404 and out["missing"][1]["error"] == "workspace_not_found"
    assert out["force_false"][0] == 404
    assert out["have"][0] == 201 and out["have"][1]["workspace"] == "have"
    for name in ("nested", "outside", "symlink", "no_client", "empty", "force_type", "extra", "not_json"):
        assert out[name][0] == 400 and out[name][1]["error"] == "bad_request", name
    for name in ("missing", "force_false", "nested", "outside", "symlink", "no_client", "empty", "force_type",
                 "extra", "not_json"):
        messages.validate("ErrorResponse", out[name][1])
    assert sessions_in(out["no_folder"]) != []           # the session of "have" only


def test_unknown_session_gives_404(tmp_path: Path) -> None:
    async def scenario() -> dict[str, Reply]:
        async with Harness(tmp_path) as h:
            sid = str(uuid.uuid4())
            body: JsonValue = {"id": str(uuid.uuid4()), "text": "hi"}
            out: dict[str, Reply] = {}
            out["get"] = await h.call("GET", f"/sessions/{sid}")
            out["delete"] = await h.call("DELETE", f"/sessions/{sid}")
            out["command"] = await h.call("POST", f"/sessions/{sid}/commands", body)
            out["interrupt"] = await h.call("POST", f"/sessions/{sid}/interrupt")
            stream = await h.stream(f"/sessions/{sid}/events")
            out["stream"] = (stream.status, {})
            return out

    out = run(scenario())
    for name in ("get", "delete", "command", "interrupt"):
        assert out[name][0] == 404 and out[name][1]["error"] == "not_found", name
        messages.validate("ErrorResponse", out[name][1])
    assert out["stream"][0] == 404


def test_unknown_paths_and_old_routes_give_404(tmp_path: Path) -> None:
    async def scenario() -> list[Reply]:
        async with Harness(tmp_path) as h:
            calls = [("GET", "/nothing"), ("PATCH", "/sessions"), ("DELETE", "/status"), ("PUT", "/sessions/x"),
                     ("POST", "/commands"), ("POST", "/session/start"), ("POST", "/session/stop"),
                     ("POST", "/session/restart"), ("POST", "/server/restart")]
            return [await h.call(method, path, {"id": str(uuid.uuid4()), "text": "hi"}) for method, path in calls]

    for status, body in run(scenario()):
        assert status == 404 and body["error"] == "not_found"
        messages.validate("ErrorResponse", body)


def test_store_failure_gives_503(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, Reply]:
        async with Harness(tmp_path, store=FailingStore()) as h:
            return await h.call("GET", "/sessions"), await h.call("GET", "/status")

    listed, status = run(scenario())
    assert listed[0] == 503 and listed[1]["error"] == "agent_unavailable"
    messages.validate("ErrorResponse", listed[1])
    assert status[0] == 200


def test_unexpected_error_gives_500_with_an_error_body(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, Reply]:
        async with Harness(tmp_path, store=BrokenStore()) as h:
            return await h.call("GET", "/sessions"), await h.call("GET", "/status")

    listed, status = run(scenario())
    assert listed[0] == 500 and listed[1]["error"] == "agent_unavailable"
    assert "RuntimeError" in field(listed[1], "message")
    messages.validate("ErrorResponse", listed[1])
    assert status[0] == 200                              # the server continues


def test_body_that_is_too_large_gives_400(tmp_path: Path) -> None:
    async def scenario() -> Reply:
        async with Harness(tmp_path) as h:
            return await h.call("POST", "/sessions", raw="x" * (1024 ** 2 + 1))

    status, body = run(scenario())
    assert status == 400 and body["error"] == "bad_request"
    messages.validate("ErrorResponse", body)


def test_session_of_the_store_without_tag(tmp_path: Path) -> None:
    async def scenario() -> tuple[str, Reply, Reply]:
        async with Harness(tmp_path) as h:
            root = h.server.catalogue.root
            assert root is not None
            (root / "x").mkdir()
            outside = h.tmp / "outside"
            chat = h.store.add(root / "x", title="from the store")
            h.store.add(outside)                          # C6: not under the root, not listed
            return (chat, check("SessionList", await h.call("GET", "/sessions")),
                    check("Session", await h.call("GET", f"/sessions/{chat}")))

    chat, listed, one = run(scenario())
    items = sessions_in(listed)
    assert [item["id"] for item in items] == [chat]
    assert items[0]["client"] is None and items[0]["title"] == "from the store"
    assert one[0] == 200 and one[1]["id"] == chat


def test_first_command_writes_the_tag(tmp_path: Path) -> None:
    async def scenario() -> tuple[str, list[tuple[str, str]]]:
        async with Harness(tmp_path) as h:
            sid = await h.create("x", client="voice_code")
            stream = await h.session_stream(sid)
            await h.command(sid, "work")
            await stream.wait_for(lambda e: e[0] == "reply")
            await asyncio.sleep(0.1)
            return sid, list(h.store.tags_written)

    sid, tags = run(scenario())
    assert len(tags) == 1
    tag = decode_tag(tags[0][1])
    assert tag is not None and tag.session == sid and tag.client == "voice_code"


def test_delete_session(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, Reply, Reply, int, list[str], bool, JsonValue]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            await h.command(sid, "work")
            await stream.wait_for(lambda e: e[0] == "reply")
            await asyncio.sleep(0.1)
            chats_before = len(h.store.chats)
            deleted = await h.call("DELETE", f"/sessions/{sid}")
            await stream.wait_end()
            again = await h.call("GET", f"/sessions/{sid}")
            second = await h.call("DELETE", f"/sessions/{sid}")
            client = h.behaviour.clients[-1]
            open_sessions = check("AgentStatus", await h.call("GET", "/status"))[1]["open_sessions"]
            return deleted, again, second, chats_before, list(h.store.chats), client.disconnected, open_sessions

    deleted, again, second, before, chats_after, disconnected, open_sessions = run(scenario())
    assert deleted == (204, {})
    assert again[0] == 404 and second[0] == 404
    assert before == 1 and chats_after == []             # the chat file is removed
    assert disconnected and open_sessions == 0


# --- commands -----------------------------------------------------------------------------

def test_voice_command_gives_status_and_reply(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[Event], str, str, FakeClient, Path]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            cid, status, body = await h.command(sid, "fix the config file")
            assert status == 202 and body == {"id": cid, "status": "accepted"}
            messages.validate("CommandAccepted", body)
            reply = await stream.wait_for(lambda e: e[0] == "reply")
            await stream.wait_for(lambda e: e == ("state", {"session": sid, "state": "idle"}),
                                  start=stream.events.index(reply))
            return list(stream.events), cid, sid, h.behaviour.clients[-1], h.root.resolve()

    events, cid, sid, client, root = run(scenario())
    assert events[0] == ("state", {"session": sid, "state": "idle"})
    assert [e[1]["text"] for e in events if e[0] == "status"] == ["Let me look at the configuration",
                                                                  "editing config.yaml"]
    assert ("reply", {"session": sid, "command_id": cid, "message": "All good. The file is fixed.",
                      "language": "en"}) in events
    assert ("state", {"session": sid, "state": "working"}) in events
    assert all("agent" not in body for _, body in events)
    assert client.prompts == ["[Voice mode] This command was spoken. The reply will be spoken."
                              "\n\nfix the config file"]
    assert client.options.permission_mode == "auto" and client.options.cwd == str(root / "x")
    assert client.options.disallowed_tools == ["AskUserQuestion"]
    assert client.options.env["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-token"


def test_text_mode_has_no_prefix_and_language_changes(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = answer_with("Zrobione, plik jest już poprawiony.")

    async def scenario() -> tuple[list[str], Event]:
        async with Harness(tmp_path, behaviour) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            _, status, _ = await h.command(sid, "napraw plik", mode="text")
            assert status == 202
            reply = await stream.wait_for(lambda e: e[0] == "reply")
            return behaviour.clients[-1].prompts, reply

    prompts, reply = run(scenario())
    assert prompts == ["napraw plik"]
    assert reply[1]["language"] == "pl"


def test_command_with_no_mode_is_a_text_command(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, list[str]]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            status, _ = await h.call("POST", f"/sessions/{sid}/commands", {"id": str(uuid.uuid4()), "text": "hi"})
            await asyncio.sleep(0.1)
            return status, h.behaviour.clients[-1].prompts

    status, prompts = run(scenario())
    assert status == 202 and prompts == ["hi"]


def test_duplicate_and_busy(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id)]   # no result yet

    async def scenario() -> tuple[str, Reply, Reply, Reply, Reply, int, Reply]:
        async with Harness(tmp_path, behaviour) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            cid, _, _ = await h.command(sid, "long work")
            again = await h.command(sid, "long work", command_id=cid)
            other = await h.command(sid, "other work")
            second = await h.create("y")                  # another session is free
            second_command = await h.command(second, "other session work")
            session = check("Session", await h.call("GET", f"/sessions/{sid}"))
            client = behaviour.clients[0]
            client.queue.put_nowait(result(client.session_id, "finished"))
            await stream.wait_for(lambda e: e[0] == "reply")
            await h.idle(sid)
            after = await h.command(sid, "long work", command_id=cid)
            return (cid, (again[1], again[2]), (other[1], other[2]), (second_command[1], second_command[2]),
                    session, len(client.prompts), (after[1], after[2]))

    cid, again, other, second, session, count, after = run(scenario())
    assert again == (202, {"id": cid, "status": "duplicate"})
    assert other[0] == 409 and other[1]["error"] == "busy"
    messages.validate("ErrorResponse", other[1])
    assert second[0] == 202 and second[1]["status"] == "accepted"
    assert session[1]["state"] == "working"
    assert after == (202, {"id": cid, "status": "duplicate"})
    assert count == 1


def test_bad_commands(tmp_path: Path) -> None:
    async def scenario() -> dict[str, Reply]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            path = f"/sessions/{sid}/commands"
            good = str(uuid.uuid4())
            out: dict[str, Reply] = {}
            out["bad_id"] = await h.call("POST", path, {"id": "x", "text": "hi"})
            out["empty"] = await h.call("POST", path, {"id": good, "text": ""})
            out["no_text"] = await h.call("POST", path, {"id": good})
            out["mode"] = await h.call("POST", path, {"id": good, "text": "hi", "mode": "shout"})
            out["extra"] = await h.call("POST", path, {"id": good, "text": "hi", "other": 1})
            out["not_json"] = await h.call("POST", path, raw="{")
            out["list"] = await h.call("POST", path, raw="[]")
            out["started"] = (len(h.behaviour.clients), {})
            return out

    out = run(scenario())
    for name in ("bad_id", "empty", "no_text", "mode", "extra", "not_json", "list"):
        assert out[name][0] == 400 and out[name][1]["error"] == "bad_request", name
        messages.validate("ErrorResponse", out[name][1])
    assert out["started"][0] == 0                       # a bad request starts no process


def test_interrupt_without_process_changes_nothing(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, int]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            reply = check("SessionResult", await h.call("POST", f"/sessions/{sid}/interrupt"))
            return reply, len(h.behaviour.clients)

    reply, started = run(scenario())
    assert reply == (200, {"session_state": "idle"})
    assert started == 0                                 # decision B5: no process starts


def test_interrupt_of_a_running_command(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id)]

    async def scenario() -> tuple[Reply, bool, Reply]:
        async with Harness(tmp_path, behaviour) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            await h.command(sid, "long work")
            await stream.wait_for(lambda e: e == ("state", {"session": sid, "state": "working"}))
            reply = check("SessionResult", await h.call("POST", f"/sessions/{sid}/interrupt"))
            await h.idle(sid)
            return reply, behaviour.clients[-1].interrupted, check(
                "Session", await h.call("GET", f"/sessions/{sid}"))

    reply, interrupted, session = run(scenario())
    assert reply[0] == 200 and reply[1]["session_state"] in ("idle", "working")
    assert interrupted
    assert session[1]["state"] == "idle"


def test_process_ends_after_the_close_grace(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, int]:
        async with Harness(tmp_path, server__session_close_grace_s=1) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            during = (await h.call("GET", "/status"))[1]["open_sessions"]
            await stream.close()
            for _ in range(500):
                if (await h.call("GET", "/status"))[1]["open_sessions"] == 0:
                    break
                await asyncio.sleep(0.01)
            return int(str(during)), int(str((await h.call("GET", "/status"))[1]["open_sessions"]))

    assert run(scenario()) == (1, 0)


# --- session streams --------------------------------------------------------------------------

def test_stream_has_the_state_first_and_each_session_its_own_events(tmp_path: Path) -> None:
    async def scenario() -> tuple[str, str, list[Event], list[Event]]:
        async with Harness(tmp_path) as h:
            first, second = await h.create("x"), await h.create("y")
            one = await h.session_stream(first)
            two = await h.session_stream(second)
            await h.command(first, "work")
            await one.wait_for(lambda e: e[0] == "reply")
            await asyncio.sleep(0.1)
            return first, second, list(one.events), list(two.events)

    first, second, one, two = run(scenario())
    assert one[0] == ("state", {"session": first, "state": "idle"})
    assert two == [("state", {"session": second, "state": "idle"})]
    assert all(body["session"] == first for _, body in one)


def test_last_reply_replay(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[Event], list[Event], str]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            cid, _, _ = await h.command(sid, "no listener")
            for _ in range(500):
                if h.server.hub.last_reply(sid) is not None:
                    break
                await asyncio.sleep(0.01)
            first = await h.session_stream(sid)
            await first.wait_for(lambda e: e[0] == "reply")
            await asyncio.sleep(0.05)
            await first.close()
            second = await h.session_stream(sid)
            await asyncio.sleep(0.1)
            return list(first.events), list(second.events), cid

    first, second, cid = run(scenario())
    assert first[0][0] == "state"
    assert first[1][0] == "reply" and first[1][1]["command_id"] == cid
    assert [name for name, _ in second] == ["state"]    # the first stream got the reply


def test_reply_too_old_is_not_replayed(tmp_path: Path) -> None:
    async def scenario() -> list[Event]:
        async with Harness(tmp_path, server__reply_replay_s=0) as h:
            sid = await h.create()
            await h.command(sid, "no listener")
            for _ in range(500):
                if h.server.hub.last_reply(sid) is not None:
                    break
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.02)
            stream = await h.session_stream(sid)
            await asyncio.sleep(0.1)
            return list(stream.events)

    assert [name for name, _ in run(scenario())] == ["state"]


def test_error_results_make_notices(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id),
                                               result(client.session_id, "failed", error=True,
                                                      subtype="error_during_execution")]

    async def scenario() -> tuple[Event, str]:
        async with Harness(tmp_path, behaviour) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            cid, _, _ = await h.command(sid, "work")
            notice = await stream.wait_for(lambda e: e[0] == "notice")
            return notice, cid

    notice, cid = run(scenario())
    assert notice[1]["kind"] == "command_failed" and notice[1]["command_id"] == cid


def test_quiet_stream_stays_open_and_loses_no_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_module, "DISCONNECT_CHECK_S", 0.02)    # many checks of the connection

    async def scenario() -> tuple[list[Event], str, str, bool]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            await asyncio.sleep(0.3)                     # no event: the server only looks at the connection
            open_after_wait = not stream.ended.is_set() and h.server.hub.stream_count(sid) == 1
            cid, _, _ = await h.command(sid, "fix the config file")
            reply = await stream.wait_for(lambda e: e[0] == "reply")
            await stream.wait_for(lambda e: e == ("state", {"session": sid, "state": "idle"}),
                                  start=stream.events.index(reply))
            return list(stream.events), sid, cid, open_after_wait

    events, sid, cid, open_after_wait = run(scenario())
    assert open_after_wait
    assert [name for name, _ in events] == ["state", "state", "status", "status", "reply", "state"]
    assert events[4][1]["command_id"] == cid and all(body["session"] == sid for _, body in events)


def test_stream_of_a_client_that_left_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_module, "DISCONNECT_CHECK_S", 0.02)

    async def scenario() -> tuple[int, int, int, int]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            hub = h.server.hub
            others = hub.agent_stream_count()            # the stream of the harness
            stream = await h.session_stream(sid)
            agent = await h.stream("/events")
            before = (hub.stream_count(sid), hub.agent_stream_count() - others)
            await stream.close()                         # the client drops the connection; the server writes nothing
            await agent.close()
            for _ in range(300):
                if hub.stream_count(sid) == 0 and hub.agent_stream_count() == others:
                    break
                await asyncio.sleep(0.01)
            return before[0], before[1], hub.stream_count(sid), hub.agent_stream_count() - others

    assert run(scenario()) == (1, 1, 0, 0)


# --- agent stream -----------------------------------------------------------------------------

def test_log_lines_at_the_level_go_to_the_agent_stream(tmp_path: Path) -> None:
    async def scenario() -> tuple[Event, list[Event], list[str]]:
        async with Harness(tmp_path) as h:
            stream = await h.stream("/events")
            logs.set_level("watchdog", "WARNING")
            logs.get("watchdog").info("not sent")
            logs.get("watchdog").warning("sent %d", 1)
            logs.get("watchdog").critical("critical line")
            event = await stream.wait_for(lambda e: e[0] == "log" and e[1]["message"] == "sent 1")
            critical = await stream.wait_for(lambda e: e[0] == "log" and e[1]["message"] == "critical line")
            await asyncio.sleep(0.1)
            return event, [critical], [field(e[1], "message") for e in stream.events if e[0] == "log"]

    event, critical, texts = run(scenario())
    assert event[1]["component"] == "watchdog" and event[1]["level"] == "WARNING" and event[1]["time"]
    assert critical[0][1]["level"] == "ERROR"            # CRITICAL is not a level of the schema
    assert "not sent" not in texts
    assert "session" not in event[1] and "agent" not in event[1]


def test_stop_sends_the_notice_and_ends_each_stream(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[Event], list[Event], int, float, list[Exception | None]]:
        async with Harness(tmp_path) as h:
            stream = await h.stream("/events")
            sid = await h.create()
            session_stream = await h.session_stream(sid)
            loop = asyncio.get_running_loop()
            start = loop.time()
            stopping = asyncio.create_task(h.stop())
            await stream.wait_end()
            await session_stream.wait_end()
            code = await stopping
            return (list(stream.events), list(session_stream.events), code, loop.time() - start,
                    [stream.error, session_stream.error])

    events, session_events, code, seconds, errors = run(scenario())
    notices = [body for name, body in events if name == "notice"]
    assert notices == [{"kind": "lifecycle", "command_id": None, "text": "Claude server stops."}]
    assert [name for name, _ in session_events] == ["state"]     # a server-level notice is not in a session stream
    assert code == 0
    assert errors == [None, None]                        # each stream has a normal end; the connection did not break
    assert seconds < 1.5                                 # the stop does not wait for the time limit of the runner


def test_stream_request_during_the_stop_gives_503(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, int, Reply]:
        async with Harness(tmp_path) as h:
            sid = await h.create()
            h.server.api.close_streams()
            agent = await h.stream("/events")
            session_stream = await h.stream(f"/sessions/{sid}/events")
            return agent.status, session_stream.status, await h.call("GET", "/events")

    agent, session_stream, reply = run(scenario())
    assert agent == 503 and session_stream == 503
    assert reply[1]["error"] == "agent_unavailable"
    messages.validate("ErrorResponse", reply[1])


def test_sigterm_and_sigint_stop_the_server_with_exit_code_0(tmp_path: Path) -> None:
    async def scenario(number: signal.Signals) -> tuple[int, int]:
        h = Harness(tmp_path)
        task = asyncio.create_task(serve(h.server))
        for _ in range(500):
            if h.server.port:
                break
            await asyncio.sleep(0.01)
        async with aiohttp.ClientSession() as http:
            async with http.get(h.url + "/status") as resp:
                status = resp.status
        os.kill(os.getpid(), number)
        return status, await asyncio.wait_for(task, 10)

    assert run(scenario(signal.SIGTERM)) == (200, 0)
    assert run(scenario(signal.SIGINT)) == (200, 0)


def test_agent_stream_has_no_session_events(tmp_path: Path) -> None:
    async def scenario() -> list[Event]:
        async with Harness(tmp_path) as h:
            stream = await h.stream("/events")
            sid = await h.create()
            await h.command(sid, "work")
            await asyncio.sleep(0.2)
            return list(stream.events)

    assert all(name in ("log", "notice") for name, _ in run(scenario()))


class RecordingAgentEvents:
    """A double of ``hub.AgentEvents``: it keeps the log lines."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str, str, str]] = []
        self.threads: list[int] = []

    def log(self, component: str, level: str, time: str, message: str) -> None:
        self.lines.append((component, level, time, message))
        self.threads.append(threading.get_ident())

    def agent_notice(self, kind: str, text: str) -> None:
        raise AssertionError("the log handler sends no notice")

    def close_agent_streams(self) -> None:
        raise AssertionError("the log handler closes no stream")


def log_record(msg: str, level: int = logging.ERROR) -> logging.LogRecord:
    return logging.LogRecord("voice_code.api", level, __file__, 1, msg, None, None)


def test_log_forwarding_limit() -> None:
    hub = RecordingAgentEvents()
    now = [100.0]
    loop = asyncio.new_event_loop()
    try:
        handler = LogForwardHandler(hub, loop, limit=2, clock=lambda: now[0])
        handler.setFormatter(logs.formatter())
        for i in range(5):
            handler.emit(log_record(f"line {i}"))
        loop.run_until_complete(asyncio.sleep(0))
        now[0] = 101.0
        handler.emit(log_record("next second", logging.CRITICAL))
        loop.run_until_complete(asyncio.sleep(0))
    finally:
        loop.close()
    handler.emit(log_record("after the loop closed"))    # no error and no line
    assert [line[3] for line in hub.lines] == ["line 0", "line 1", "3 log lines were not sent to the clients (limit)",
                                               "next second"]
    assert [line[1] for line in hub.lines] == ["ERROR", "ERROR", "WARNING", "ERROR"]
    assert all(line[2] for line in hub.lines)            # each line has its time


def test_log_line_of_another_thread_goes_through_the_loop() -> None:
    hub = RecordingAgentEvents()

    async def scenario() -> int:
        handler = LogForwardHandler(hub, asyncio.get_running_loop())
        handler.setFormatter(logs.formatter())
        await asyncio.to_thread(handler.handle, log_record("from a thread", logging.WARNING))
        for _ in range(200):
            if hub.lines:
                break
            await asyncio.sleep(0.01)
        return threading.get_ident()

    loop_thread = run(scenario())
    assert [(line[1], line[3]) for line in hub.lines] == [("WARNING", "from a thread")]
    assert hub.threads == [loop_thread]                  # the hub has no lock: only the loop thread calls it


# --- the workspace root (decision B4) ----------------------------------------------------------

def test_invalid_root_gives_404_and_an_error_log(tmp_path: Path) -> None:
    missing = tmp_path / "no-such-root"

    async def scenario() -> tuple[Reply, Reply, Reply, Reply, list[Event]]:
        async with Harness(tmp_path, root=missing) as h:
            late = await h.stream("/events")             # as the Agent Broker: it opens the stream after the start
            created = await h.call("POST", "/sessions", {"client": "c", "workspace": "x", "force": True})
            refused = await late.wait_for(lambda e: e[0] == "log" and e[1]["level"] == "ERROR")
            assert str(missing) in field(refused[1], "message")
            status = check("AgentStatus", await h.call("GET", "/status"))
            conf = check("ConfigValues", await h.call("GET", "/config"))
            listed = check("SessionList", await h.call("GET", "/sessions"))
            lines: list[Event] = []
            while not h.start_log.queue.empty():
                item = h.start_log.queue.get_nowait()
                if item is not None:
                    lines.append(item)
            return created, status, conf, listed, lines

    created, status, conf, listed, lines = run(scenario())
    assert created[0] == 404 and created[1]["error"] == "workspace_not_found"
    assert str(missing) in field(created[1], "message")
    messages.validate("ErrorResponse", created[1])
    assert status[0] == 200 and conf[0] == 200 and listed == (200, {"sessions": []})
    assert not missing.exists()                          # nothing is made
    errors = [body for name, body in lines if name == "log" and body["level"] == "ERROR"]
    assert any(str(missing) in field(body, "message") for body in errors)


def test_root_in_the_clone_of_the_system_gives_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clone = tmp_path / "clone"
    (clone / "inside").mkdir(parents=True)
    monkeypatch.setattr(workspace_module, "OWN_CLONE", clone)

    async def scenario() -> Reply:
        async with Harness(tmp_path, root=clone / "inside") as h:
            return await h.call("POST", "/sessions", {"client": "c", "workspace": "x", "force": True})

    status, body = run(scenario())
    assert status == 404 and body["error"] == "workspace_not_found"
    assert "clone of the system" in field(body, "message")


# --- configuration ------------------------------------------------------------------------------

def test_configuration_api(tmp_path: Path) -> None:
    async def scenario() -> tuple[dict[str, Reply], int, str]:
        async with Harness(tmp_path) as h:
            out: dict[str, Reply] = {}
            out["all"] = check("ConfigValues", await h.call("GET", "/config"))
            out["one"] = check("ConfigValue", await h.call("GET", "/config/language.threshold"))
            out["level"] = check("ConfigSetResult", await h.call("PUT", "/config/logging.levels.api",
                                                                 {"value": "DEBUG"}))
            out["port"] = check("ConfigSetResult", await h.call("PUT", "/config/listen.port", {"value": 9443}))
            out["root"] = check("ConfigSetResult", await h.call("PUT", "/config/server.workspace_root",
                                                                {"value": "/other"}))
            out["grace"] = check("ConfigSetResult", await h.call("PUT", "/config/server.session_close_grace_s",
                                                                 {"value": 5}))
            out["type"] = await h.call("PUT", "/config/listen.port", {"value": "x"})
            out["range"] = await h.call("PUT", "/config/language.threshold", {"value": 2})
            out["missing"] = await h.call("PUT", "/config/nothing.here", {"value": 1})
            out["get_missing"] = await h.call("GET", "/config/nothing.here")
            out["no_value"] = await h.call("PUT", "/config/listen.port", {})
            out["not_json"] = await h.call("PUT", "/config/listen.port", raw="x")
            out["languages"] = check("ConfigSetResult", await h.call("PUT", "/config/language.supported",
                                                                     {"value": ["en"]}))
            out["after"] = await h.call("GET", "/config/listen.port")
            return out, logging.getLogger("voice_code.api").level, h.config.path.read_text(encoding="utf-8")

    out, level, text_now = run(scenario())
    values = out["all"][1]["values"]
    assert isinstance(values, list)
    keys = [v["key"] for v in values if isinstance(v, dict)]
    assert "server.workspace_root" in keys and "server.session_close_grace_s" in keys
    assert "credentials.secrets.claude_code_token.entry" in keys
    for removed in ("claude.repo_path", "listen.cert_file", "credentials.secrets.api_user.entry",
                    "credentials.secrets.api_password.entry", "credentials.secrets.tls_private_key.entry"):
        assert removed not in keys
    assert out["one"] == (200, {"key": "language.threshold", "value": 0.7})
    assert out["level"][1] == {"key": "logging.levels.api", "value": "DEBUG", "applied": "now"}
    assert level == logging.DEBUG
    assert out["port"][1] == {"key": "listen.port", "value": 9443, "applied": "at_restart"}
    assert out["root"][1]["applied"] == "at_restart" and out["grace"][1]["applied"] == "now"
    assert all(out[name][0] == 400 for name in ("type", "range", "no_value", "not_json"))
    assert out["missing"][0] == 404 and out["get_missing"][0] == 404
    assert out["languages"][1]["applied"] == "now"
    assert out["after"][1]["value"] == 9443              # the API shows the saved value
    assert "port: 9443" in text_now and "api: DEBUG" in text_now
    for name in ("type", "range", "missing", "get_missing", "no_value", "not_json"):
        messages.validate("ErrorResponse", out[name][1])


def test_workspace_root_keeps_the_start_value_until_restart(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, str]:
        async with Harness(tmp_path) as h:
            await h.call("PUT", "/config/server.workspace_root", {"value": (h.tmp / "other").as_posix()})
            return await h.call("POST", "/sessions", {"client": "c", "workspace": "x", "force": True}), str(h.root)

    (status, body), root = run(scenario())
    assert status == 201 and field(body, "workspace_path").startswith(str(Path(root).resolve()))


def test_model_and_effort_change_only_the_default(tmp_path: Path) -> None:
    """Decision M2a: PUT /config does not change the open sessions. New processes use the new values."""
    behaviour = Behaviour()
    behaviour.answer = answer_with("ok")

    async def scenario() -> tuple[list[FakeClient], dict[str, str], list[Event]]:
        async with Harness(tmp_path, behaviour) as h:
            first = await h.create("x")
            one = await h.session_stream(first)
            await h.idle(first)
            applied: dict[str, str] = {}
            for key, value in (("claude.model", "sonnet"), ("claude.effort", "high")):
                status, body = await h.call("PUT", f"/config/{key}", {"value": value})
                assert status == 200, body
                applied[key] = field(body, "applied")
            await asyncio.sleep(0.1)
            second = await h.create("y")
            await h.session_stream(second)
            await h.idle(second)
            return list(behaviour.clients), applied, [e for e in one.events if e[0] in ("reply", "state")]

    clients, applied, events = run(scenario())
    assert applied == {"claude.model": "now", "claude.effort": "now"}
    assert len(clients) == 2
    assert clients[0].models == [] and clients[0].prompts == []
    assert (clients[0].options.model, clients[0].options.effort) == ("opus", "medium")
    assert (clients[1].options.model, clients[1].options.effort) == ("sonnet", "high")
    assert events == [events[0]]                          # no reply and no state change


def test_slash_setting_changes_its_session_and_the_default(tmp_path: Path) -> None:
    """Decision M3: /effort typed in a session changes its tag and the configuration, not the other sessions."""
    behaviour = Behaviour()

    def respond(client: FakeClient, prompt: str) -> list[Message]:
        sid = client.session_id
        if prompt.startswith("/effort"):
            return [init(sid), result(sid, f"Set effort level to {prompt.split()[1]} (this session only)")]
        return [init(sid), result(sid, "ok")]

    behaviour.answer = respond

    async def scenario() -> tuple[list[FakeClient], str, JsonValue, Tag | None]:
        async with Harness(tmp_path, behaviour) as h:
            first, second = await h.create("x"), await h.create("y")
            await h.session_stream(first)
            await h.session_stream(second)
            _, status, body = await h.command(first, "/effort high", mode="text")
            assert status == 202, body
            await h.idle(first)
            await asyncio.sleep(0.2)
            await h.idle(second)
            record = await h.server.catalogue.get(first)
            assert record is not None and record.claude_session_id is not None
            tag = decode_tag(h.store.chats[record.claude_session_id].tag)
            return list(behaviour.clients), first, h.config.get("claude.effort"), tag

    clients, first, effort, tag = run(scenario())
    assert len(clients) == 2
    origin = next(client for client in clients if client.prompts == ["/effort high"])
    other = next(client for client in clients if client is not origin)
    assert other.prompts == [] and other.models == []
    assert effort == "high"
    assert tag is not None and tag.session == first and tag.effort == "high" and tag.model is None


def test_slash_commands_have_no_prefix_done_and_unknown(tmp_path: Path) -> None:
    behaviour = Behaviour()

    def respond(client: FakeClient, prompt: str) -> list[Message]:
        sid = client.session_id
        if prompt == "/compact":
            return [init(sid), result(sid, "")]
        if prompt.startswith("/effort"):
            return [init(sid), result(sid, "Set effort level to high (this session only): more work")]
        return [init(sid), result(sid, "Set model to `Sonnet` for this session only")]

    behaviour.answer = respond

    async def scenario() -> tuple[FakeClient, list[JsonObject], JsonValue, JsonValue]:
        async with Harness(tmp_path, behaviour) as h:
            sid = await h.create()
            stream = await h.session_stream(sid)
            replies: list[JsonObject] = []
            for text_ in ("/compact", "/claude model sonnet", "/status", "/effort high"):
                start = len(stream.events)
                cid, status, _ = await h.command(sid, text_)
                assert status == 202
                reply = await stream.wait_for(lambda e: e[0] == "reply" and e[1]["command_id"] == cid, start=start)
                await h.idle(sid)
                replies.append(reply[1])
            await asyncio.sleep(0.1)
            return behaviour.clients[-1], replies, h.config.get("claude.model"), h.config.get("claude.effort")

    client, replies, model, effort = run(scenario())
    assert client.prompts[:3] == ["/compact", "/model sonnet", "/effort high"]      # no voice-mode prefix
    assert client.options.model == "opus" and client.options.effort == "medium"
    assert [r["message"] for r in replies[:3]] == ["Done.", "Set model to `Sonnet` for this session only",
                                                  "Unknown command /status"]
    assert all(r["language"] == "en" for r in replies)
    assert model == "sonnet" and effort == "high"          # a slash command keeps the value in the configuration


# --- small parts ----------------------------------------------------------------------------------

def test_status_tracker() -> None:
    tracker = StatusTracker()
    assert tracker.stream({"type": "content_block_start", "content_block": {"type": "thinking"}}) is None
    assert tracker.stream({"type": "content_block_delta",
                           "delta": {"type": "thinking_delta", "thinking": "I will read"}}) is None
    assert tracker.stream({"type": "content_block_stop"}) == "I will read"
    assert tracker.tool("Read", {"file_path": "/a/b/notes.md"}) == "reading notes.md"
    assert tracker.tool("Read", {"file_path": "/a/b/notes.md"}) is None
    assert tracker.retry(2, 10) == "the API failed, retry 2 of 10"
    assert describe_tool("Bash", {"command": "git status --short && echo"}) == "running git status --short &&"
    assert describe_tool("mcp__github__create_pr", {}) == "using github"
    assert approval_line("Edit", {"file_path": "C:\\r\\a.py", "old_string": "x"}) == "Approved: Edit C:\\r\\a.py"


def test_reply_language_threshold() -> None:
    lang = ReplyLanguage("en", lambda: 0.7, lambda t: ("pl", 0.5) if t == "low" else ("pl", 0.9))
    assert lang.update("low") == "en"
    assert lang.update("high") == "pl"
    assert lang.update("") == "pl"
    lang.reset()
    assert lang.current == "en"


def test_real_language_detector() -> None:
    from claude_code_server.language import lingua_detector
    detect = lingua_detector(["en", "pl"])
    english = detect("The tests pass and the change is pushed to the branch.")
    polish = detect("Testy przechodzą, a zmiana jest wysłana na gałąź.")
    assert english is not None and polish is not None
    assert english[0] == "en" and polish[0] == "pl"


def test_auth_pattern() -> None:
    assert looks_like_auth_failure("Invalid API key · Please run /login")
    assert not looks_like_auth_failure("You've hit your session limit · resets 3:45pm")


def test_claude_env() -> None:
    env = claude_env("tok", settings.PROJECT / "src" / "x.py", "/usr/bin/python3")
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "tok"
    assert env["GIT_CONFIG_COUNT"] == "2" and env["GIT_CONFIG_VALUE_0"] == ""
    assert env["GIT_CONFIG_VALUE_1"].startswith('!"/usr/bin/python3" "')
    assert "VOICE_CODE_VAULT_HOME" not in env
    assert claude_env("tok", Path("/h.py"), "py", Path("/vault"))["VOICE_CODE_VAULT_HOME"] == str(Path("/vault"))


def test_git_credential_helper(tmp_path: Path) -> None:
    conf = settings.load(local_path=None)
    out = io.StringIO()
    code = answer("get", io.StringIO("protocol=https\nhost=github.com\n\n"), out, conf,
                  lambda entry, key: ("ghp_token", ""))
    assert code == 0
    assert out.getvalue() == "username=x-access-token\npassword=ghp_token\n"
    assert answer("store", io.StringIO("protocol=https\n\n"), io.StringIO(), conf) == 0
    log_text = (tmp_path / "server.log").read_text(encoding="utf-8")
    assert "GitHub npstash/all 01" in log_text and "ghp_token" not in log_text


def test_committed_configuration_loads() -> None:
    conf = settings.load(local_path=None)
    keys = [key for key, _ in conf.items()]
    assert "recognition errors" in conf.get_str("claude.voice_mode_prefix")
    assert conf.get("listen.host") == "127.0.0.1" and conf.get("listen.port") == 38444
    assert conf.get("server.workspace_root") == "/workspaces" and conf.get("server.session_close_grace_s") == 60
    assert [key for key in keys if key.startswith("credentials.secrets.")] == [
        "credentials.secrets.claude_code_token.entry", "credentials.secrets.claude_code_token.key"]
    assert "listen.cert_file" not in keys and "claude.repo_path" not in keys
    assert settings.applies_at_restart("listen.port") and settings.applies_at_restart("server.workspace_root")
    assert not settings.applies_at_restart("server.reply_replay_s")
    assert not settings.applies_at_restart("server.session_close_grace_s")


def test_slash_parse() -> None:
    from claude_code_server.slash import Slash, names, parse

    assert parse("/model opus") == Slash("model", "opus")
    assert parse("  /claude model opus ") == Slash("model", "opus")
    assert parse("/claude /compact keep the plan") == Slash("compact", "keep the plan")
    adr = parse("/create-adr 20261008-073000-00")
    assert adr is not None and adr.text == "/create-adr 20261008-073000-00"
    assert parse("/claude") == Slash("claude", "")
    assert parse("/home/x is broken") is None
    assert parse("fix /model") is None
    assert parse("") is None
    assert names([{"name": "clear", "aliases": ["reset"]}, "model", {"x": 1}]) == {"clear", "reset", "model"}


def test_no_tls_or_authentication_left_in_the_component() -> None:
    root = Path(__file__).resolve().parent.parent
    words = ("certtool", "tls_private_key", "api_user", "api_password", "CLAUDE_REPO", "ssl_context", "WWW-Authenticate")
    found = [f"{path.name}: {word}" for path in sorted((root / "src").rglob("*.py"))
             for word in words if word in path.read_text(encoding="utf-8")]
    assert found == []


# --- start without the broker schema (decision G5a) ---------------------------------------------

def test_missing_broker_schema_ends_the_start_with_exit_code_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> JsonObject:
        raise messages.SchemaNotFoundError("the schema file is missing")

    log_file = tmp_path / "start.log"
    monkeypatch.setattr(settings, "LOG_FILE", log_file)
    monkeypatch.setattr(messages, "set_start", lambda folder: None)
    monkeypatch.setattr(messages, "schema", missing)
    try:
        assert app_module.main() == 1
        text = log_file.read_text(encoding="utf-8")
    finally:
        logs.setup({}, None)
    assert "ERROR" in text and "setup.sh" in text and "the schema file is missing" in text
