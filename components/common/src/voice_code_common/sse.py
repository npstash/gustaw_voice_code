"""Server-Sent Events: encode on the server, decode on the client.

Each event has the field ``event`` (the type) and one ``data`` line with a JSON body.
Events have no ``id`` (DESIGN.md, section 8.3).
"""
from __future__ import annotations

import codecs
import json
from collections.abc import AsyncIterator
from typing import Protocol

from .jsontypes import JsonValue


class ByteStream(Protocol):
    """A body that gives its bytes in chunks, e.g. ``aiohttp.ClientResponse.content``."""

    def iter_any(self) -> AsyncIterator[bytes]: ...


def encode(event: str, body: JsonValue) -> bytes:
    data = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {data}\n\n".encode("utf-8")


COMMENT = b": keep-alive\n\n"


class Decoder:
    """Collect lines and give complete events as (type, JSON body)."""

    def __init__(self) -> None:
        self._event = ""
        self._data: list[str] = []
        self._buffer = ""

    def feed(self, text: str) -> list[tuple[str, JsonValue]]:
        self._buffer += text
        events: list[tuple[str, JsonValue]] = []
        while True:
            index = self._buffer.find("\n")
            if index < 0:
                break
            line = self._buffer[:index].rstrip("\r")
            self._buffer = self._buffer[index + 1:]
            event = self._line(line)
            if event is not None:
                events.append(event)
        return events

    def _line(self, line: str) -> tuple[str, JsonValue] | None:
        if line == "":
            if not self._data and not self._event:
                return None
            event = self._event or "message"
            data = "\n".join(self._data)
            self._event, self._data = "", []
            return event, json.loads(data) if data else None
        if line.startswith(":"):
            return None
        field, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if field == "event":
            self._event = value
        elif field == "data":
            self._data.append(value)
        return None


async def read_events(content: ByteStream) -> AsyncIterator[tuple[str, JsonValue]]:
    """Read events from an aiohttp response body (``response.content``)."""
    decoder = Decoder()
    text = codecs.getincrementaldecoder("utf-8")()
    async for chunk in content.iter_any():
        for event in decoder.feed(text.decode(chunk)):
            yield event
