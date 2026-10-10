"""Tests of the maintenance parts: command channel menus, log channel, model downloader.

These parts do no voice processing.
"""
import asyncio
import hashlib
import logging

import pytest
from aiohttp import web

from discord_voice_code import downloader, logchannel, settings
from discord_voice_code.menus import CommandChannel
from discord_voice_code.plan import ModelPlan
from discord_voice_code.server_client import ServerClient
from voice_code_common import logs, tls

from fake_server import PASSWORD, USER, FakeServer


@pytest.fixture(autouse=True)
def levels():
    logs.setup({}, None, settings.COMPONENTS)
    yield


def copy_config(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(settings.CONFIG_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    return settings.load(path)


# --- command channel ------------------------------------------------------------------

def test_menus(tmp_path):
    async def scenario():
        server = FakeServer(tmp_path)
        await server.start()
        client = ServerClient(server.url, tls.client_context(server.cert), USER, PASSWORD, reconnect_s=lambda: 0.2)
        await client.start()
        await client.wait_connected(5)
        conf = copy_config(tmp_path)
        restarts = []
        menu = CommandChannel(conf, client, settings.COMPONENTS, lambda: ["state: Listening"],
                              lambda: restarts.append(3))
        out = {}
        try:
            out["hello"] = await menu.handle("hello")
            out["status"] = await menu.handle("1")
            out["stop"] = await menu.handle("3")
            out["start"] = await menu.handle("2")
            out["levels"] = await menu.handle("7")
            out["set_level"] = await menu.handle("1 debug")
            out["bad_level"] = await menu.handle("1 loud")
            out["all"] = await menu.handle("9 warning")
            out["server_levels"] = await menu.handle("10 debug")
            out["back"] = await menu.handle("0")
            out["config"] = await menu.handle("8")
            number = [k for k, _ in conf.items()].index("guard.enabled") + 1
            out["set_guard"] = await menu.handle(f"{number} true")
            ids = [k for k, _ in conf.items()].index("discord.allowed_user_ids") + 1
            out["set_ids"] = await menu.handle(f"{ids} 111, 222")
            out["bad_value"] = await menu.handle(f"{number} maybe")
            await menu.handle("0")
            out["server"] = await menu.handle("9")
            port = [k for k, _ in server.config.items()].index("listen.port") + 1
            out["server_set"] = await menu.handle(f"{port} 9000")
            out["server_bad"] = await menu.handle(f"{port} x")
            await menu.handle("0")
            out["restart_bot"] = await menu.handle("5")
            out["restart_server"] = await menu.handle("6")
            out["unknown"] = await menu.handle("42")
            return out, restarts, conf, server.config
        finally:
            await client.close()
            await server.stop()

    out, restarts, conf, server_config = asyncio.run(scenario())
    main_list = "1. Status\n2. Start Claude"
    for key in ("hello", "status", "stop", "start", "back", "restart_bot", "unknown"):
        assert main_list in out[key], key
    assert out["hello"].startswith("Send a number from the list.")
    assert "Bot:\n  state: Listening" in out["status"]
    assert "git commit: 0123456789ab" in out["status"] and "connection: connected" in out["status"]
    assert out["stop"].startswith("Claude session: stopped")
    assert out["start"].startswith("Claude session: idle")
    assert "9. all bot components" in out["levels"]
    assert "10. all server components (api INFO)" in out["levels"]
    assert out["set_level"].startswith("Log level DEBUG: bot watchdog.")
    assert out["server_levels"].startswith("Log level DEBUG: server api.")
    assert "10. all server components (api DEBUG)" in out["server_levels"]
    assert "the level must be one of" in out["bad_level"]
    assert out["all"].startswith("Log level WARNING:")
    assert logs.levels_now(["segmenter"]) == {"segmenter": "WARNING"}
    assert conf.get("logging.levels.watchdog") == "WARNING"
    assert "guard.enabled = true" in out["set_guard"] and conf.get("guard.enabled") is True
    assert conf.get("discord.allowed_user_ids") == ["111", "222"]
    assert "not true or false" in out["bad_value"]
    assert "listen.port = 38443" in out["server"]
    assert out["server_set"].startswith("listen.port = 9000: applies at restart.")
    assert server_config["listen.port"] == 9000
    assert server_config["logging.levels.api"] == "DEBUG"
    assert out["server_bad"].startswith("listen.port: 'x' is not an integer")
    assert restarts == [3]
    assert out["restart_server"].startswith("The server restarts.")
    assert out["unknown"].startswith("There is no command 42.")
    saved = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    assert "# safety limit" in saved and "watchdog: WARNING" in saved


def test_status_when_server_is_down(tmp_path):
    async def scenario():
        server = FakeServer(tmp_path)
        await server.start()
        url, cert = server.url, server.cert
        await server.stop()
        client = ServerClient(url, tls.client_context(cert), USER, PASSWORD, reconnect_s=lambda: 5,
                              request_timeout_s=2)
        await client.start()
        menu = CommandChannel(copy_config(tmp_path), client, settings.COMPONENTS, lambda: [], lambda: None)
        try:
            return await menu.handle("1"), await menu.handle("2")
        finally:
            await client.close()

    status, start = asyncio.run(scenario())
    assert "connection: not connected" in status and "status not available" in status
    assert start.startswith("Server: the server is not reachable")


# --- log channel ------------------------------------------------------------------------

def test_pack():
    lines = ["a" * 1500, "b" * 600, "c" * 10, "d" * 4500]
    out = logchannel.pack(lines)
    assert all(len(m) <= 2000 for m in out)
    assert out[0] == "a" * 1500
    assert out[1] == "b" * 600 + "\n" + "c" * 10
    assert "".join(out[2:]) == "d" * 4500


def test_channel_handler_batches_and_keeps_lines_on_failure():
    async def scenario():
        sent = []
        fail = [True]

        async def send(text):
            if fail[0]:
                fail[0] = False
                raise RuntimeError("Discord is down")
            sent.append(text)

        handler = logchannel.ChannelLogHandler(period_s=0.05)
        logs.add_handler(handler)
        try:
            logs.get("segmenter").info("before the connection")
            handler.attach(send)
            for i in range(3):
                logs.get("repair").info("line %d", i)
            await asyncio.sleep(0.3)
        finally:
            logs.remove_handler(handler)
            await handler.close_async()
        return sent

    sent = asyncio.run(scenario())
    text = "\n".join(sent)
    assert "INFO segmenter before the connection" in text
    assert text.count("INFO repair line") == 3
    assert len(sent) == 1


# --- downloader --------------------------------------------------------------------------

def test_downloader(tmp_path):
    data = bytes(range(256)) * 5000
    digest = hashlib.sha256(data).hexdigest()

    async def scenario():
        requests = []

        async def model(request):
            requests.append((request.method, request.headers.get("Range")))
            if request.method == "HEAD":
                return web.Response(headers={"Content-Length": str(len(data))})
            start = 0
            status = 200
            if request.headers.get("Range"):
                start = int(request.headers["Range"].split("=")[1].rstrip("-"))
                status = 206
            response = web.StreamResponse(status=status, headers={"Content-Length": str(len(data) - start)})
            await response.prepare(request)
            await response.write(data[start:])
            return response

        async def broken(request):
            return web.Response(status=404)

        app = web.Application()
        app.router.add_route("*", "/files/model.bin", model)
        app.router.add_route("*", "/files/missing.bin", broken)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}/files"
        folder = tmp_path / "models"
        try:
            good = downloader.ModelFile("m", f"{base}/model.bin", digest)
            first = await downloader.fetch_all([good], folder)
            count_first = len(requests)
            second = await downloader.fetch_all([good], folder)
            count_second = len(requests) - count_first
            path = first[good]
            path.unlink()
            part = folder / "model.bin.part"
            part.write_bytes(data[:1000])
            third = await downloader.fetch_all([good], folder)
            wrong = downloader.ModelFile("m", f"{base}/model.bin", "0" * 64)
            with pytest.raises(downloader.DownloadError):
                await downloader.fetch_all([wrong], folder, attempts=1)
            with pytest.raises(downloader.DownloadError):
                await downloader.fetch_all([downloader.ModelFile("x", f"{base}/missing.bin")], folder, attempts=1)
            return first, second, third, count_second, requests, folder
        finally:
            await runner.cleanup()

    first, second, third, count_second, requests, folder = asyncio.run(scenario())
    path = list(first.values())[0]
    assert path.read_bytes() == data
    assert count_second == 1          # only the size check
    assert ("GET", "bytes=1000-") in requests
    assert not (folder / "model.bin.part").exists()


def test_model_plan(tmp_path):
    conf = copy_config(tmp_path)
    plan = ModelPlan(conf.get, settings.MODELS_DIR)
    conf.set("repair.enabled", True, save=False)
    assert plan.names() == ["whisper_tiny_en", "whisper_tiny", "piper_en", "piper_gosia", "qwen25_0_5b"]
    conf.set("repair.enabled", False, save=False)
    assert "qwen25_0_5b" not in plan.names()
    conf.set("repair.enabled", True, save=False)
    assert plan.whisper_name("pl") == "whisper_tiny" and plan.whisper_language("pl") == "pl"
    assert plan.first_path("piper_en", ".onnx").name == "en_US-lessac-medium.onnx"
    assert len(plan.files()) == 7


def test_back_is_first_and_escaped(tmp_path):
    """Discord showed "0. Back" after "9. ..." as "10. Back" (2026-10-10)."""
    from discord_voice_code import menus

    async def scenario():
        conf = copy_config(tmp_path)
        menu = menus.CommandChannel(conf, None, settings.COMPONENTS, lambda: [], lambda: None)
        out = await menu.handle("7")
        lines = out.splitlines()
        back_at = lines.index("Menu:") + 1
        return lines[back_at], await menu.handle("0")

    first, after_back = asyncio.run(scenario())
    assert first == "0\\. Back"
    assert "Commands:" in after_back
