import asyncio
import io
import logging
import uuid
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path

import pytest

from claude_code_server import settings
from claude_code_server.git_credential import answer
from claude_code_server.language import ReplyLanguage
from claude_code_server import session as session_module
from claude_code_server.session import check_repo_path, claude_env, looks_like_auth_failure
from claude_code_server.status import StatusTracker, approval_line, describe_tool
from claude_agent_sdk import Message, PermissionResultAllow, ToolPermissionContext
from voice_code_common import logs, messages
from voice_code_common.jsontypes import JsonObject, JsonValue

from helpers import Behaviour, Event, FakeClient, Harness, PASSWORD, Reply, USER, field, init, result, text, tool


def run[T](coro: Coroutine[object, object, T]) -> T:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def own_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The pytest folders are in the real clone. A fake clone lets the tests use a working repository.
    monkeypatch.setattr(session_module, "OWN_CLONE", tmp_path / "server-clone")


@pytest.fixture(autouse=True)
def quiet_logs(tmp_path: Path) -> Iterator[None]:
    # The default of the committed configuration: only ERROR lines go to the clients.
    logs.setup({c: "ERROR" for c in settings.COMPONENTS}, tmp_path / "server.log", settings.COMPONENTS)
    yield
    logs.setup({}, None)


def kinds(events: list[Event]) -> list[str]:
    return [e[0] for e in events]


# --- the main flow ----------------------------------------------------------------------

def test_voice_command_gives_status_and_reply(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[Event], str, str | None, str | None]:
        async with Harness(tmp_path) as h:
            await h.connect_events()
            cid, status, body = await h.command("fix the config file")
            assert status == 202 and body == {"id": cid, "status": "accepted"}
            reply = await h.wait_for(lambda e: e[0] == "reply")
            await h.wait_for(lambda e: e == ("state", {"state": "idle"}), start=h.events.index(reply))
            client = h.behaviour.clients[-1]
            assert client.prompts == ["[Voice mode] This command was spoken. The reply will be spoken."
                                      "\n\nfix the config file"]
            assert client.options.permission_mode == "auto"
            assert client.options.disallowed_tools == ["AskUserQuestion"]
            assert client.options.include_partial_messages is True
            assert client.options.env["CLAUDE_CODE_OAUTH_TOKEN"] == "oauth-token"
            return h.events, cid, h.server.session.session_id, h.server.session.state_file.read()

    events, cid, sid, saved = run(scenario())
    statuses = [e[1]["text"] for e in events if e[0] == "status"]
    assert statuses == ["Let me look at the configuration", "editing config.yaml"]
    assert ("reply", {"command_id": cid, "message": "All good. The file is fixed.", "language": "en"}) in events
    assert ("state", {"state": "working"}) in events
    assert sid == saved and sid is not None
    for event, body in events:
        messages.validate_event(event, body)


def test_text_mode_has_no_prefix_and_language_changes(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id),
                                               result(client.session_id, "Zrobione, plik jest już poprawiony.")]

    async def scenario() -> tuple[list[str], Event, JsonObject]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            cid, status, _ = await h.command("napraw plik", mode="text")
            reply = await h.wait_for(lambda e: e[0] == "reply")
            _, st = await h.call("GET", "/status")
            return behaviour.clients[-1].prompts, reply, st

    prompts, reply, st = run(scenario())
    assert prompts == ["napraw plik"]
    assert reply[1]["language"] == "pl"
    assert st["language"] == "pl"
    messages.validate("ServerStatus", st)


def test_duplicate_and_busy(tmp_path: Path) -> None:
    gate = asyncio.Event
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id)]   # no result yet

    async def scenario() -> tuple[str, tuple[str, int, JsonObject], tuple[str, int, JsonObject], JsonObject, tuple[str, int, JsonObject], int]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            cid, status, body = await h.command("long work")
            again = await h.command("long work", command_id=cid)
            other = await h.command("other work")
            st = (await h.call("GET", "/status"))[1]
            client = behaviour.clients[-1]
            client.queue.put_nowait(result(client.session_id, "finished"))
            await h.wait_for(lambda e: e[0] == "reply")
            after = await h.command("long work", command_id=cid)
            return cid, again, other, st, after, len(client.prompts)

    cid, again, other, st, after, count = run(scenario())
    assert again[1:] == (202, {"id": cid, "status": "duplicate"})
    assert other[1] == 409 and other[2]["error"] == "busy"
    assert st["current_command"] == cid and st["session_state"] == "working"
    assert after[1:] == (202, {"id": cid, "status": "duplicate"})
    assert count == 1


def test_bad_requests_and_authentication(tmp_path: Path) -> None:
    async def scenario() -> dict[str, Reply]:
        async with Harness(tmp_path) as h:
            out = {}
            out["no_auth"] = await h.call("GET", "/status", headers={})
            out["wrong"] = await h.call("GET", "/status", headers=h.auth(USER, "wrong"))
            out["bad_id"] = await h.call("POST", "/commands", {"id": "x", "text": "hi"})
            out["empty"] = await h.call("POST", "/commands", {"id": str(uuid.uuid4()), "text": ""})
            out["unknown"] = await h.call("GET", "/nothing")
            out["not_json"] = await h.call("PUT", "/config/server.reply_replay_s", None)
            return out

    out = run(scenario())
    assert out["no_auth"][0] == 401 and out["no_auth"][1]["error"] == "unauthorized"
    assert out["wrong"][0] == 401
    assert out["bad_id"][0] == 400 and out["empty"][0] == 400
    assert out["unknown"][0] == 404 and out["unknown"][1]["error"] == "not_found"
    assert out["not_json"][0] == 400
    for status, body in out.values():
        messages.validate("ErrorResponse", body)


def test_error_results_make_notices(tmp_path: Path) -> None:
    behaviour = Behaviour()
    answers: Iterator[Callable[[str], list[Message]]] = iter([
        lambda sid: [init(sid), result(sid, "You've hit your session limit · resets 3:45pm", error=True)],
        lambda sid: [init(sid), text(sid, "Please log in", error="authentication_failed"),
                     result(sid, "Invalid API key · Please run /login", error=True)],
    ])
    behaviour.answer = lambda client, prompt: next(answers)(client.session_id)

    async def scenario() -> tuple[list[Event], str, str]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            first, _, _ = await h.command("one")
            await h.wait_for(lambda e: e[0] == "notice" and e[1]["command_id"] == first)
            await h.wait_for(lambda e: e == ("state", {"state": "idle"}), start=len(h.events) - 1)
            second, _, _ = await h.command("two")
            await h.wait_for(lambda e: e[0] == "notice" and e[1]["command_id"] == second)
            return h.events, first, second

    events, first, second = run(scenario())
    notices = [e[1] for e in events if e[0] == "notice" and e[1]["kind"] == "command_failed"]
    assert notices[0] == {"kind": "command_failed", "command_id": first,
                          "text": "You've hit your session limit · resets 3:45pm"}
    assert notices[1]["text"] == "Claude login expired"
    assert not any(e[0] == "reply" for e in events)


def test_stop_interrupts_and_start_resumes(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id)]

    async def scenario() -> tuple[list[Event], Reply, Reply, Reply, tuple[str, int, JsonObject], str | None, list[FakeClient], str]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            cid, _, _ = await h.command("long")
            await h.wait_for(lambda e: e == ("state", {"state": "working"}))
            stop = await h.call("POST", "/session/stop")
            sid = h.server.session.session_id
            busy = await h.command("while stopped")
            start = await h.call("POST", "/session/start")
            restart = await h.call("POST", "/session/restart")
            return h.events, stop, start, restart, busy, sid, behaviour.clients, cid

    events, stop, start, restart, busy, sid, clients, cid = run(scenario())
    assert stop == (200, {"session_state": "stopped"})
    assert start == (200, {"session_state": "idle"})
    assert restart == (200, {"session_state": "idle"})
    assert busy[1] == 409
    assert clients[0].interrupted and clients[0].disconnected
    assert clients[1].options.resume == sid and clients[2].options.resume == sid
    notices = [e[1] for e in events if e[0] == "notice"]
    assert {"kind": "lifecycle", "command_id": cid, "text": "The command was interrupted."} in notices
    assert {"kind": "lifecycle", "command_id": None, "text": "Claude is stopped."} in notices
    assert {"kind": "lifecycle", "command_id": None, "text": "Claude session resumed."} in notices


def test_crash_resumes_session_and_fails_open_command(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id)]

    async def scenario() -> tuple[list[Event], str, str | None, list[FakeClient]]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            cid, _, _ = await h.command("work")
            await h.wait_for(lambda e: e == ("state", {"state": "working"}))
            sid = h.server.session.session_id
            behaviour.clients[-1].crash("exit code 1")
            await h.wait_for(lambda e: e[0] == "notice" and e[1]["text"] == "Claude session resumed.")
            await h.wait_for(lambda e: e == ("state", {"state": "idle"}), start=len(h.events) - 2)
            return h.events, cid, sid, behaviour.clients

    events, cid, sid, clients = run(scenario())
    notices = [e[1] for e in events if e[0] == "notice"]
    assert {"kind": "command_failed", "command_id": cid,
            "text": "Claude Code stopped during the command."} in notices
    assert any(n["text"] == "Claude Code stopped. The session resumes." for n in notices)
    assert any(e[0] == "log" and e[1]["level"] == "ERROR" for e in events)
    assert not any(e[0] == "status" and e[1]["kind"] != "activity" for e in events)
    assert len(clients) == 2 and clients[1].options.resume == sid


def test_repeated_crashes_stop_the_retries(tmp_path: Path) -> None:
    behaviour = Behaviour()

    async def scenario() -> tuple[list[Event], str, int]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            for _ in range(4):
                await h.wait_for(lambda e: e == ("state", {"state": "idle"}), start=len(h.events) - 1)
                behaviour.clients[-1].crash()
                await h.wait_for(lambda e: e[0] == "notice" and "stopped" in field(e[1], "text"), start=len(h.events))
            await asyncio.sleep(0.2)
            return h.events, h.server.session.state, len(behaviour.clients)

    events, state, count = run(scenario())
    assert state == "stopped"
    assert count == 4
    assert field(events[-1][1], "text").startswith("Claude Code stopped too often")


def test_failed_resume_starts_new_session_and_sends_the_command_again(tmp_path: Path) -> None:
    behaviour = Behaviour()
    old = str(uuid.uuid4())
    behaviour.unknown_sessions = {old}

    async def scenario() -> tuple[str | None, str | None, list[FakeClient]]:
        h = Harness(tmp_path, behaviour)
        h.server.session.state_file.write(old)
        h.server.session.session_id = old
        async with h:
            for _ in range(300):
                if len(behaviour.clients) == 2 and h.server.session.state == "idle":
                    break
                await asyncio.sleep(0.01)
            await h.connect_events()
            cid, status, _ = await h.command("hello")
            await h.wait_for(lambda e: e[0] == "reply")
            return h.server.session.session_id, h.server.session.state_file.read(), behaviour.clients

    sid, saved, clients = run(scenario())
    assert sid != old and saved == sid
    assert clients[0].options.resume == old and clients[1].options.resume is None


def test_silence_check_drops_command_and_restarts(tmp_path: Path) -> None:
    behaviour = Behaviour()
    behaviour.answer = lambda client, prompt: [init(client.session_id)]

    async def scenario() -> tuple[int, list[Event], str]:
        h = Harness(tmp_path, behaviour, claude__silence_restart_s=1)
        h.server.session._sleep = lambda d: asyncio.sleep(min(d, 0.05))
        task = asyncio.create_task(h.server.run())
        h._task = None
        for _ in range(300):
            if h.server.port and h.server.session.state == "idle":
                break
            await asyncio.sleep(0.01)
        import aiohttp
        h.http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=h.ssl_client))
        await h.connect_events()
        cid, _, _ = await h.command("hang")
        code = await asyncio.wait_for(task, 10)
        await h.disconnect_events()
        await h.http.close()
        return code, h.events, cid

    code, events, cid = run(scenario())
    assert code == 3
    assert any(e[0] == "notice" and e[1]["kind"] == "command_dropped" and e[1]["command_id"] == cid
               for e in events)


def test_last_reply_replay(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[Event], list[Event], str]:
        async with Harness(tmp_path) as h:
            cid, _, _ = await h.command("no listener")
            for _ in range(300):
                if h.server.hub.last_reply is not None:
                    break
                await asyncio.sleep(0.01)
            await h.connect_events()
            await h.wait_for(lambda e: e[0] == "reply")
            await asyncio.sleep(0.05)
            await h.disconnect_events()
            first = list(h.events)
            h.events.clear()
            await h.connect_events()
            await asyncio.sleep(0.1)
            return first, list(h.events), cid

    first, second, cid = run(scenario())
    assert first[0] == ("state", {"state": "idle"})
    assert first[1][0] == "reply" and first[1][1]["command_id"] == cid
    assert kinds(second) == ["state"]


def test_reply_too_old_is_not_replayed(tmp_path: Path) -> None:
    async def scenario() -> list[Event]:
        async with Harness(tmp_path, server__reply_replay_s=0) as h:
            await h.command("no listener")
            for _ in range(300):
                if h.server.hub.last_reply is not None:
                    break
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.02)
            await h.connect_events()
            await asyncio.sleep(0.1)
            return list(h.events)

    assert kinds(run(scenario())) == ["state"]


def test_configuration_api(tmp_path: Path) -> None:
    async def scenario() -> tuple[dict[str, Reply], int, str]:
        async with Harness(tmp_path) as h:
            out = {}
            out["all"] = await h.call("GET", "/config")
            out["one"] = await h.call("GET", "/config/language.threshold")
            out["level"] = await h.call("PUT", "/config/logging.levels.api", {"value": "DEBUG"})
            out["port"] = await h.call("PUT", "/config/listen.port", {"value": 9443})
            out["type"] = await h.call("PUT", "/config/listen.port", {"value": "x"})
            out["range"] = await h.call("PUT", "/config/language.threshold", {"value": 2})
            out["missing"] = await h.call("PUT", "/config/nothing.here", {"value": 1})
            out["languages"] = await h.call("PUT", "/config/language.supported", {"value": ["en"]})
            return out, logging.getLogger("voice_code.api").level, h.config.path.read_text(encoding="utf-8")

    out, level, text_now = run(scenario())
    values = out["all"][1]["values"]
    assert isinstance(values, list)
    keys = [v["key"] for v in values if isinstance(v, dict)]
    assert "claude.repo_path" in keys and "credentials.secrets.api_user.entry" in keys
    assert out["one"] == (200, {"key": "language.threshold", "value": 0.7})
    assert out["level"] == (200, {"key": "logging.levels.api", "value": "DEBUG", "applied": "now"})
    assert level == logging.DEBUG
    assert out["port"] == (200, {"key": "listen.port", "value": 9443, "applied": "at_restart"})
    assert out["type"][0] == 400 and out["range"][0] == 400
    assert out["missing"][0] == 404
    assert out["languages"][1]["applied"] == "now"
    assert "port: 9443" in text_now and "api: DEBUG" in text_now


def test_server_restart_exit_code(tmp_path: Path) -> None:
    async def scenario() -> tuple[Reply, int]:
        h = Harness(tmp_path)
        task = asyncio.create_task(h.server.run())
        for _ in range(300):
            if h.server.port and h.server.session.state == "idle":
                break
            await asyncio.sleep(0.01)
        import aiohttp
        h.http = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=h.ssl_client))
        answer_ = await h.call("POST", "/server/restart")
        code = await asyncio.wait_for(task, 10)
        await h.http.close()
        return answer_, code

    answer_, code = run(scenario())
    assert answer_ == (200, {"status": "restarting"})
    assert code == 3


def test_approval_is_logged(tmp_path: Path) -> None:
    async def scenario() -> PermissionResultAllow:
        async with Harness(tmp_path) as h:
            allow = await h.server.session._approve("Bash", {"command": "git push --force"}, ToolPermissionContext())
            return allow

    allow = run(scenario())
    assert allow.behavior == "allow"
    lines = (tmp_path / "server.log").read_text(encoding="utf-8")
    assert "INFO claude_session Approved: Bash git push --force" in lines


# --- small parts ---------------------------------------------------------------------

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


def test_repo_path_check(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        check_repo_path(str(tmp_path / "missing"))
    clone = tmp_path / "server-clone"
    (clone / ".git").mkdir(parents=True)
    nested = clone / "projects" / "nested"
    (nested / ".git").mkdir(parents=True)
    submodule = tmp_path / "parent" / "work-sub"
    submodule.mkdir(parents=True)
    (submodule / ".git").write_text("gitdir: ../.git/modules/work-sub\n", encoding="utf-8")
    for refused in (clone, nested, submodule):      # SRS.md, REQ-113
        with pytest.raises(ValueError):
            check_repo_path(str(refused))
    other = tmp_path / "other"
    (other / ".git").mkdir(parents=True)
    assert check_repo_path(str(other)) == other.resolve()
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / ".git").write_text("gitdir: /repos/main/.git/worktrees/x\n", encoding="utf-8")
    assert check_repo_path(str(worktree)) == worktree.resolve()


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
    assert conf.get("claude.repo_path") == "/repo"
    assert "recognition errors" in conf.get_str("claude.voice_mode_prefix")
    assert conf.get("listen.port") == 38443
    assert settings.applies_at_restart("listen.port")
    assert not settings.applies_at_restart("server.reply_replay_s")


def test_settings_apply_now_or_at_restart(tmp_path: Path) -> None:
    """claude.model and claude.effort apply to the open session at once; restart keys keep the start value."""
    behaviour = Behaviour()

    def answer(client: FakeClient, prompt: str) -> list[Message]:
        sid = client.session_id
        if prompt.startswith("/effort"):
            return [init(sid), result(sid, f"Set effort level to {prompt.split()[1]} (this session only)")]
        if "slow" in prompt:
            return [init(sid)]          # the command stays open; the test ends it
        return [init(sid), result(sid, "ok")]

    behaviour.answer = answer

    async def put(h: Harness, key: str, value: JsonValue) -> str:
        status, body = await h.call("PUT", f"/config/{key}", {"value": value})
        assert status == 200, body
        return field(body, "applied")

    async def idle(h: Harness) -> None:
        for _ in range(300):
            if h.server.session.current is None and h.server.session.state == "idle":
                return
            await asyncio.sleep(0.01)
        raise AssertionError("the session did not become idle")

    async def scenario() -> tuple[FakeClient, dict[str, str], list[Event], list[str], str, str | Path | None, str]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            client = behaviour.clients[-1]
            applied = {"claude.model": await put(h, "claude.model", "sonnet")}
            start = len(h.events)
            applied["claude.effort"] = await put(h, "claude.effort", "high")
            await idle(h)
            internal_events = [e for e in h.events[start:] if e[0] in ("reply", "state")]
            # A command waits while the server applies a setting, then goes to Claude.
            cid, status, _ = await h.command("slow work", "text")
            assert status == 202
            await put(h, "claude.effort", "max")            # a command is open: after the command
            prompts_while_open = list(client.prompts)
            client.queue.put_nowait(result(client.session_id, "slow done"))
            await h.wait_for(lambda e: e[0] == "reply" and e[1]["command_id"] == cid)
            await idle(h)
            old_repo = h.config.get_str("claude.repo_path")
            new_repo = tmp_path / "other-repo"
            (new_repo / ".git").mkdir(parents=True)
            applied["claude.repo_path"] = await put(h, "claude.repo_path", new_repo.as_posix())
            applied["claude.git_credentials"] = await put(h, "claude.git_credentials.entry", "GitHub other 01")
            await h.call("POST", "/session/restart")
            return (client, applied, internal_events, prompts_while_open, old_repo,
                    behaviour.clients[-1].options.cwd, h.config.get_str("claude.repo_path"))

    client, applied, internal_events, prompts_while_open, old_repo, cwd, saved = run(scenario())
    assert applied == {"claude.model": "now", "claude.effort": "now",
                       "claude.repo_path": "at_restart", "claude.git_credentials": "now"}
    assert client.models == ["sonnet"]
    assert internal_events == []                        # no reply and no state change for the clients
    assert "/effort max" not in prompts_while_open
    assert client.prompts == ["/effort high", "slow work", "/effort max"]
    assert cwd == str(Path(old_repo).resolve())         # Restart Claude keeps the start value
    assert saved.endswith("other-repo")


# --- slash commands (SRS.md, section 5.4) ------------------------------------------------------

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


def test_slash_commands_have_no_prefix_done_and_unknown(tmp_path: Path) -> None:
    behaviour = Behaviour()

    def answer(client: FakeClient, prompt: str) -> list[Message]:
        sid = client.session_id
        if prompt == "/compact":
            return [init(sid), result(sid, "")]
        if prompt.startswith("/effort"):
            return [init(sid), result(sid, "Set effort level to high (this session only): more work")]
        return [init(sid), result(sid, "Set model to `Sonnet` for this session only")]

    behaviour.answer = answer

    async def scenario() -> tuple[FakeClient, list[JsonObject], JsonValue, JsonValue]:
        async with Harness(tmp_path, behaviour) as h:
            await h.connect_events()
            replies = []
            for text_ in ("/compact", "/claude model sonnet", "/status", "/claude reset", "/effort high"):
                start = len(h.events)
                cid, status, _ = await h.command(text_)
                assert status == 202
                reply = await h.wait_for(lambda e: e[0] == "reply" and e[1]["command_id"] == cid, start=start)
                await h.wait_for(lambda e: True, start=start)
                for _ in range(200):
                    if h.server.session.state == "idle":
                        break
                    await asyncio.sleep(0.01)
                replies.append(reply[1])
            return behaviour.clients[-1], replies, h.config.get("claude.model"), h.config.get("claude.effort")

    client, replies, model, effort = run(scenario())
    assert client.prompts == ["/compact", "/model sonnet", "/reset", "/effort high"]   # no voice-mode prefix
    assert client.options.model == "opus" and client.options.effort == "medium"
    assert effort == "high"
    assert [r["message"] for r in replies[:3]] == ["Done.", "Set model to `Sonnet` for this session only",
                                                  "Unknown command /status"]
    assert all(r["language"] == "en" for r in replies)
    assert model == "sonnet"                                              # /model is kept in the configuration


# --- log forwarding (SRS.md, REQ-091) ------------------------------------------------------

def test_log_lines_at_the_level_go_to_the_clients(tmp_path: Path) -> None:
    async def scenario() -> tuple[Event, list[Event]]:
        async with Harness(tmp_path) as h:
            await h.connect_events()
            logs.set_level("watchdog", "WARNING")
            logs.get("watchdog").info("not sent")
            logs.get("watchdog").warning("sent %d", 1)
            event = await h.wait_for(lambda e: e[0] == "log" and e[1]["message"] == "sent 1")
            await asyncio.sleep(0.1)
            return event, [e for e in h.events if e[0] == "log"]

    event, log_events = run(scenario())
    assert event[1]["component"] == "watchdog" and event[1]["level"] == "WARNING" and event[1]["time"]
    assert not any(e[1]["message"] == "not sent" for e in log_events)
    messages.validate_event(*event)


def test_log_forwarding_limit() -> None:
    from claude_code_server.app import LogForwardHandler

    published = []
    now = [100.0]
    hub = type("Hub", (), {"log": lambda self, *a: published.append(a)})()
    loop = asyncio.new_event_loop()
    try:
        handler = LogForwardHandler(hub, loop, limit=2, clock=lambda: now[0])
        handler.setFormatter(logs.formatter())

        def record(msg: str) -> logging.LogRecord:
            return logging.LogRecord("voice_code.api", logging.ERROR, __file__, 1, msg, None, None)

        for i in range(5):
            handler.emit(record(f"line {i}"))
        loop.run_until_complete(asyncio.sleep(0))
        now[0] = 101.0
        handler.emit(record("next second"))
        loop.run_until_complete(asyncio.sleep(0))
    finally:
        loop.close()
    texts = [p[3] for p in published]
    assert texts == ["line 0", "line 1", "3 log lines were not sent to the clients (limit)", "next second"]
