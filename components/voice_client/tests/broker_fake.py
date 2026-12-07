"""The verified fake of the Agent Broker: tests/fake_broker.py of the client library of the Agent Broker.

The Agent Broker folder comes from dependencies.txt. Without it, the tests that import this module
are skipped: the repository of the Agent Broker is private, so CI has no copy of it.
"""
from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from aiohttp import web

from gustaw_voice_code_voice_client import dependencies
from gustaw_voice_code_voice_client.jsontypes import JsonObject

COMPONENT = Path(__file__).resolve().parents[1]

try:
    BROKER = dependencies.find("gustaw_agent_broker", COMPONENT)
except dependencies.DependencyError:
    pytest.skip("the Agent Broker folder is missing", allow_module_level=True)
sys.path.insert(0, str(BROKER / "components" / "client" / "tests"))

from fake_broker import PASSWORD, USERNAME, FakeBroker, make_tls_files  # noqa: E402

# The events of the agent for one command: (event type, body without agent and session).
type Script = Callable[[str, str, str], list[tuple[str, JsonObject]]]


@dataclass
class ScriptedBroker(FakeBroker):
    """The fake broker with an agent that answers each accepted command.

    The agent sends the events of ``script(command_id, text, mode)``, then the state idle.
    ``commands`` holds the body of each accepted command.
    """
    script: Script | None = None
    commands: list[JsonObject] = field(default_factory=list)

    async def _command(self, request: web.Request) -> web.Response:
        response = await super()._command(request)
        body = await request.json()
        if response.status == 202 and isinstance(body, dict):
            self.commands.append(body)
            asyncio.get_running_loop().create_task(self._play(request.match_info["id"], body))
        return response

    async def _play(self, session_id: str, body: JsonObject) -> None:
        session = self.sessions[session_id]
        agent = str(session["agent"])
        await asyncio.sleep(0.02)
        if self.script is not None:
            for event, fields in self.script(str(body["id"]), str(body["text"]), str(body.get("mode", "text"))):
                self.push(session_id, event, {"agent": agent, "session": session_id, **fields})
                await asyncio.sleep(0.01)
        session["state"] = "idle"
        self.push(session_id, "state", {"agent": agent, "session": session_id, "state": "idle"})


__all__ = ["BROKER", "PASSWORD", "USERNAME", "FakeBroker", "Script", "ScriptedBroker", "make_tls_files"]
