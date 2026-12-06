"""Command-line mode of the voice client.

Read one command from each line of standard input. Send it with the mode text.
Print each server event as one line: the event type, a space, the JSON body.
Load no Discord library, no audio library and no model. Print no log lines.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import AsyncIterator, Callable

from gustaw_voice_code_voice_client import config as cfg
from gustaw_voice_code_voice_client.jsontypes import JsonObject, JsonValue
from gustaw_voice_code_voice_client import logs, tls, vault

from . import settings
from .server_client import ServerClient, ServerError

CONNECT_TIMEOUT_S = 15.0
END_KINDS = ("command_failed", "command_dropped", "lifecycle")


def format_event(event: str, body: JsonValue) -> str:
    return f"{event} {json.dumps(body, ensure_ascii=False, separators=(',', ':'))}"


async def stdin_lines() -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            return
        yield line


async def run(
    conf: cfg.ConfigFile,
    secrets: vault.Secrets,
    lines: AsyncIterator[str],
    out: Callable[[str], None],
    err: Callable[[str], None],
    command_timeout_s: float | None = None,
) -> int:
    finished: dict[str, asyncio.Event] = {}

    def on_event(event: str, body: JsonObject) -> None:
        out(format_event(event, body))
        command_id = body.get("command_id")
        if isinstance(command_id, str) and command_id and (
                event == "reply" or (event == "notice" and body["kind"] in END_KINDS)):
            # The end can come before send_command returns, for example after a retry.
            finished.setdefault(command_id, asyncio.Event()).set()

    client = ServerClient(
        conf.get_str("server.url"), tls.client_context(settings.ca_file(conf.get_str("server.ca_file"))),
        secrets.get("server_user"), secrets.get("server_password"),
        reconnect_s=lambda: conf.get_float("server.reconnect_s"), on_event=on_event)
    await client.start()
    code = 0
    try:
        if not await client.wait_connected(CONNECT_TIMEOUT_S):
            err(f"error the server {conf.get_str('server.url')} is not reachable")
            return 1
        async for line in lines:
            text = line.strip()
            if not text:
                continue
            try:
                command_id = await client.send_command(text, "text")
            except ServerError as exc:
                err(f"error {exc}")
                code = 1
                continue
            done = finished.setdefault(command_id, asyncio.Event())
            try:
                await asyncio.wait_for(done.wait(), command_timeout_s)
            except asyncio.TimeoutError:
                err(f"error no answer to the command {command_id}")
                code = 1
        return code
    finally:
        await client.close()


def main() -> int:
    logs.setup({}, None, settings.COMPONENTS)
    logs.add_handler(logging.NullHandler())
    try:
        conf = settings.load()
        settings.ca_file(conf.get_str("server.ca_file"))
        secrets = vault.from_config(settings.PROJECT, conf.section("credentials")).open(
            ["server_user", "server_password"])
    except (cfg.ConfigError, vault.SecretError) as exc:
        print(f"error {exc}", file=sys.stderr)
        return 1

    def out(text: str) -> None:
        print(text, flush=True)

    def err(text: str) -> None:
        print(text, file=sys.stderr, flush=True)

    try:
        return asyncio.run(run(conf, secrets, stdin_lines(), out, err))
    except KeyboardInterrupt:
        return 0
