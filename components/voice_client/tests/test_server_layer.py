"""CI tests of the server layer through the command-line mode."""
import asyncio
import json
import ssl
import subprocess
import sys
from collections.abc import AsyncIterator, Iterable, Iterator
from pathlib import Path

import pytest

from gustaw_voice_code_voice_client import cli, settings
from gustaw_voice_code_voice_client.server_client import DeliveryFailed, ServerClient, ServerError
from gustaw_voice_code_voice_client import config as cfg
from gustaw_voice_code_voice_client import logs, messages, tls
from gustaw_voice_code_voice_client.jsontypes import JsonObject, JsonValue
from gustaw_voice_code_voice_client.vault import FakeSecrets

from fake_server import PASSWORD, USER, FakeServer

SECRETS = FakeSecrets({"server_user": USER, "server_password": PASSWORD})


@pytest.fixture(autouse=True)
def no_logs() -> Iterator[None]:
    logs.setup({}, None, settings.COMPONENTS)
    yield


def client_config(tmp_path: Path, server: FakeServer) -> cfg.ConfigFile:
    text = settings.CONFIG_FILE.read_text(encoding="utf-8")
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    conf = settings.load(path, None)
    conf.set("server.url", server.url)
    conf.set("server.ca_file", server.cert.as_posix())
    conf.set("server.reconnect_s", 1)
    return conf


async def lines_of(*items: str) -> AsyncIterator[str]:
    for item in items:
        yield item + "\n"


def parse(lines: Iterable[str]) -> list[tuple[str, JsonObject]]:
    out: list[tuple[str, JsonObject]] = []
    for line in lines:
        event, _, body = line.partition(" ")
        out.append((event, json.loads(body)))
    return out


def test_scripted_conversation(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, list[str], list[str], list[JsonObject]]:
        server = FakeServer(tmp_path)
        await server.start()
        conf = client_config(tmp_path, server)
        out: list[str] = []
        err: list[str] = []
        try:
            code = await cli.run(conf, SECRETS, lines_of("hello", "", "  second command  "),
                                 out.append, err.append, command_timeout_s=5)
        finally:
            await server.stop()
        return code, out, err, server.commands

    code, out, err, commands = asyncio.run(scenario())
    assert code == 0 and err == []
    events = parse(out)
    for event, body in events:
        messages.validate_event(event, body)
    assert [c["text"] for c in commands] == ["hello", "second command"]
    assert all(c["mode"] == "text" for c in commands)
    replies = [b["message"] for e, b in events if e == "reply"]
    assert replies == ["Done: hello", "Done: second command"]
    expected = [
        ("state", {"state": "idle"}),
        ("state", {"state": "working"}),
        ("status", {"kind": "activity", "text": "working on hello"}),
        ("reply", {"command_id": commands[0]["id"], "message": "Done: hello", "language": "en"}),
        ("state", {"state": "idle"}),
        ("state", {"state": "working"}),
        ("status", {"kind": "activity", "text": "working on second command"}),
    ]
    assert events[:len(expected)] == expected


def test_failed_command_ends_with_its_notice(tmp_path: Path) -> None:
    def script(command_id: str, text: str, mode: str) -> list[tuple[str, JsonObject]]:
        return [("notice", {"kind": "command_failed", "command_id": command_id,
                            "text": "You've hit your session limit · resets 3:45pm"})]

    async def scenario() -> tuple[int, list[tuple[str, JsonObject]], list[JsonObject]]:
        server = FakeServer(tmp_path, script)
        await server.start()
        conf = client_config(tmp_path, server)
        out: list[str] = []
        err: list[str] = []
        try:
            code = await cli.run(conf, SECRETS, lines_of("one", "two"), out.append, err.append,
                                 command_timeout_s=5)
        finally:
            await server.stop()
        return code, parse(out), server.commands

    code, events, commands = asyncio.run(scenario())
    assert code == 0 and len(commands) == 2
    assert [b["kind"] for e, b in events if e == "notice"] == ["command_failed", "command_failed"]


def test_command_sent_again_with_the_same_id(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, list[JsonObject], list[tuple[str, JsonObject]]]:
        server = FakeServer(tmp_path)
        server.drop_next_answers = 1
        await server.start()
        conf = client_config(tmp_path, server)
        out: list[str] = []
        err: list[str] = []
        try:
            code = await cli.run(conf, SECRETS, lines_of("only once"), out.append, err.append,
                                 command_timeout_s=10)
        finally:
            await server.stop()
        return code, server.commands, parse(out)

    code, commands, events = asyncio.run(scenario())
    assert code == 0
    assert len(commands) == 2 and commands[0]["id"] == commands[1]["id"]
    assert len([e for e in events if e[0] == "reply"]) == 1


def test_server_not_reachable(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, list[str], list[str]]:
        server = FakeServer(tmp_path)
        await server.start()
        conf = client_config(tmp_path, server)
        await server.stop()
        out: list[str] = []
        err: list[str] = []
        cli.CONNECT_TIMEOUT_S = 1.5
        try:
            return await cli.run(conf, SECRETS, lines_of("hello"), out.append, err.append), out, err
        finally:
            cli.CONNECT_TIMEOUT_S = 15.0

    code, out, err = asyncio.run(scenario())
    assert code == 1 and out == []
    assert err[0].startswith("error the server") and "not reachable" in err[0]


def test_wrong_password(tmp_path: Path) -> None:
    async def scenario() -> tuple[int, list[str]]:
        server = FakeServer(tmp_path)
        await server.start()
        conf = client_config(tmp_path, server)
        cli.CONNECT_TIMEOUT_S = 1.5
        err: list[str] = []
        discarded: list[str] = []
        try:
            code = await cli.run(conf, FakeSecrets({"server_user": USER, "server_password": "bad"}),
                                 lines_of("hello"), discarded.append, err.append)
            return code, err
        finally:
            cli.CONNECT_TIMEOUT_S = 15.0
            await server.stop()

    code, err = asyncio.run(scenario())
    assert code == 1


def make_client(server: FakeServer, events: list[tuple[str, JsonObject]] | None = None,
                connections: list[bool] | None = None) -> ServerClient:
    def on_event(event: str, body: JsonObject) -> None:
        if events is not None:
            events.append((event, body))

    def on_connection(value: bool) -> None:
        if connections is not None:
            connections.append(value)

    return ServerClient(server.url, tls.client_context(server.cert), USER, PASSWORD,
                        reconnect_s=lambda: 0.2, on_event=on_event, on_connection=on_connection)


def test_reconnect_after_the_stream_breaks(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[bool], list[tuple[str, JsonObject]], str, list[JsonObject]]:
        server = FakeServer(tmp_path)
        await server.start()
        events: list[tuple[str, JsonObject]] = []
        connections: list[bool] = []
        client = make_client(server, events, connections)
        await client.start()
        try:
            assert await client.wait_connected(5)
            server.break_streams()
            for _ in range(300):
                if connections == [True, False, True] and client.state == "idle":
                    break
                await asyncio.sleep(0.01)
            command_id = await client.send_command("after reconnect", "voice")
            await client.wait_state(lambda s: s == "working", 5)
            await client.wait_state(lambda s: s == "idle", 5)
            return connections, events, command_id, server.commands
        finally:
            await client.close()
            await server.stop()

    connections, events, command_id, commands = asyncio.run(scenario())
    assert connections == [True, False, True]
    assert commands[-1] == {"id": command_id, "text": "after reconnect", "mode": "voice"}
    assert [e for e in events if e[0] == "state"][:2] == [("state", {"state": "idle"})] * 2


def test_stopped_server_refuses_commands_and_other_calls(tmp_path: Path) -> None:
    async def scenario() -> tuple[JsonObject, JsonObject, JsonObject, list[JsonObject], JsonValue, JsonObject, JsonObject]:
        server = FakeServer(tmp_path)
        await server.start()
        client = make_client(server)
        await client.start()
        try:
            await client.wait_connected(5)
            stopped = await client.session("stop")
            await client.wait_state(lambda s: s == "stopped", 5)
            reasons: list[str] = []
            with pytest.raises(DeliveryFailed) as failed:
                await client.send_command("x", "voice", on_wait=reasons.append, timeout_s=0.5, notice_s=0.2)
            assert failed.value.reason == "stopped" and reasons == ["stopped", "stopped"]
            started = await client.session("start")
            status = await client.status()
            values = await client.config()
            one = await client.config_value("server.reply_replay_s")
            changed = await client.set_config("listen.port", 9000)
            with pytest.raises(ServerError):
                await client.set_config("listen.port", "x")
            with pytest.raises(ServerError):
                await client.config_value("nothing")
            restart = await client.restart_server()
            return stopped, started, status, values, one, changed, restart
        finally:
            await client.close()
            await server.stop()

    stopped, started, status, values, one, changed, restart = asyncio.run(scenario())
    assert stopped == {"session_state": "stopped"} and started == {"session_state": "idle"}
    assert status["git_commit"] == "0123456789ab"
    assert {"key": "listen.port", "value": 38443} in values
    assert one == 600
    assert changed == {"key": "listen.port", "value": 9000, "applied": "at_restart"}
    assert restart == {"status": "restarting"}


def test_delivery_notices_every_interval_then_fails_or_succeeds(tmp_path: Path) -> None:
    """a notice with the reason every DELIVERY_NOTICE_INTERVAL, up to DELIVERY_TIMEOUT."""
    async def scenario() -> tuple[str, list[str], list[str], str, list[JsonObject]]:
        server = FakeServer(tmp_path)
        await server.start()
        client = make_client(server)
        await client.start()
        try:
            await client.wait_connected(5)
            server.publish("state", {"state": "working"})
            await client.wait_state(lambda s: s == "working", 5)
            busy: list[str] = []
            with pytest.raises(DeliveryFailed) as failed:
                await client.send_command("x", "voice", on_wait=busy.append, timeout_s=1.0, notice_s=0.3)
            late: list[str] = []
            idle: JsonObject = {"state": "idle"}
            asyncio.get_running_loop().call_later(0.45, server.publish, "state", idle)
            command_id = await client.send_command("y", "voice", on_wait=late.append, timeout_s=2.0, notice_s=0.3)
            return failed.value.reason, busy, late, command_id, server.commands
        finally:
            await client.close()
            await server.stop()

    reason, busy, late, command_id, commands = asyncio.run(scenario())
    assert reason == "busy" and busy == ["busy", "busy", "busy"]
    assert late == ["busy"] and commands[-1]["id"] == command_id


def test_typed_command_waits_in_the_queue_while_the_server_is_busy(tmp_path: Path) -> None:
    """busy does not count against DELIVERY_TIMEOUT; no notice while queued."""
    async def scenario() -> tuple[list[str], list[bool], str, list[JsonObject]]:
        server = FakeServer(tmp_path)
        await server.start()
        client = make_client(server)
        await client.start()
        try:
            await client.wait_connected(5)
            server.publish("state", {"state": "working"})
            await client.wait_state(lambda s: s == "working", 5)
            notices: list[str] = []
            queued: list[bool] = []
            idle: JsonObject = {"state": "idle"}
            asyncio.get_running_loop().call_later(0.8, server.publish, "state", idle)
            command_id = await client.send_command("typed", "text", on_wait=notices.append,
                                                   on_queued=queued.append, timeout_s=0.5, notice_s=0.2)
            return notices, queued, command_id, server.commands
        finally:
            await client.close()
            await server.stop()

    notices, queued, command_id, commands = asyncio.run(scenario())
    assert notices == [] and queued == [True, False]
    assert commands[-1]["id"] == command_id


def test_delivery_to_an_unreachable_server(tmp_path: Path) -> None:
    async def scenario() -> tuple[str, list[str]]:
        client = ServerClient("https://127.0.0.1:9", tls.client_context(FakeServer(tmp_path).cert), USER, PASSWORD,
                              reconnect_s=lambda: 0.1)
        await client.start()
        try:
            reasons: list[str] = []
            with pytest.raises(DeliveryFailed) as failed:
                await client.send_command("x", "voice", on_wait=reasons.append, timeout_s=0.5, notice_s=0.2)
            return failed.value.reason, reasons
        finally:
            await client.close()

    reason, reasons = asyncio.run(scenario())
    assert reason == "unreachable" and reasons == ["unreachable", "unreachable"]


def test_cli_loads_no_discord_and_no_audio_library() -> None:
    code = ("import sys, gustaw_voice_code_voice_client.cli, gustaw_voice_code_voice_client.server_client\n"
            "bad = [m for m in ('discord', 'numpy', 'soxr', 'onnxruntime', 'openvino', 'openvino_genai', 'piper')"
            " if m in sys.modules]\n"
            "print(bad)\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"


def test_committed_configuration_loads() -> None:
    conf = settings.load(local_path=None)
    assert conf.get_str("server.url").startswith("https://")
    assert conf.get_str("server.ca_file") == ""
    with pytest.raises(cfg.ConfigError, match="server.ca_file is empty"):
        settings.ca_file(conf.get_str("server.ca_file"))
    assert settings.user_allowed(["1", "2"], 2) and not settings.user_allowed(["1"], 2)
    assert settings.user_allowed(["*"], 99)


def test_configuration_checks(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(settings.CONFIG_FILE.read_text(encoding="utf-8").replace(
        "model: silero_vad ", "model: nothing "), encoding="utf-8")
    with pytest.raises(cfg.ConfigError):
        settings.load(path, None)
    path.write_text(settings.CONFIG_FILE.read_text(encoding="utf-8").replace(
        "vad_threshold: 0.5", "vad_threshold: 0.95"), encoding="utf-8")
    with pytest.raises(cfg.ConfigError):
        settings.load(path, None)
    path.write_text(settings.CONFIG_FILE.read_text(encoding="utf-8").replace(
        "    revision: e197310d1fe6d5b40d0ce84c2614a547de21cb62\n", ""), encoding="utf-8")
    with pytest.raises(cfg.ConfigError, match="no revision"):
        settings.load(path, None)


def test_local_values_of_the_machine(tmp_path: Path) -> None:
    """local values replace the defaults; menus write only the local file."""
    local = tmp_path / "local.yaml"
    local.write_text("server:\n  reconnect_s: 9\nold_section:\n  enabled: true\n", encoding="utf-8")
    conf = settings.load(settings.CONFIG_FILE, local)
    assert conf.get("server.reconnect_s") == 9 and conf.unknown_keys == ["old_section.enabled"]
    conf.set("guard.enabled", True)
    assert "guard:" in local.read_text(encoding="utf-8")


def test_log_event_is_not_in_the_bot_log(tmp_path: Path) -> None:
    """The server keeps its own log file."""
    import logging

    from gustaw_voice_code_voice_client.server_client import ServerClient

    records: list[logging.LogRecord] = []

    class Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = Collector()
    root = logging.getLogger(logs.ROOT)
    root.addHandler(handler)
    events: list[str] = []
    try:
        client = ServerClient("https://127.0.0.1:1", ssl.create_default_context(), "u", "p", reconnect_s=lambda: 1.0,
                              on_event=lambda e, b: events.append(e))
        asyncio.run(client._event("log", {"component": "api", "level": "ERROR",
                                          "time": "2026-10-18 08:50:00", "message": "it failed"}))
    finally:
        root.removeHandler(handler)
    assert records == [] and events == ["log"]
