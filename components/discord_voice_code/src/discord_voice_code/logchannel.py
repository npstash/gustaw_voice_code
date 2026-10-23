"""Send the log lines to the Discord log channel (SRS.md, REQ-087 to REQ-089).

Group lines into messages of up to 2000 characters. Send a message at most
every 2 seconds. Keep the lines from before the Discord connection and send
them after it, up to a limit.
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable

LIMIT = 2000
PERIOD_S = 2.0
KEEP_LINES = 500


def pack(lines: list[str], limit: int = LIMIT) -> list[str]:
    """Group lines into messages of up to ``limit`` characters. Cut a line that is too long."""
    out: list[str] = []
    current = ""
    for line in lines:
        while len(line) > limit:
            if current:
                out.append(current)
                current = ""
            out.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            out.append(current)
            current = line
        else:
            current = candidate
    if current:
        out.append(current)
    return out


class ChannelLogHandler(logging.Handler):
    """A logging handler. ``attach(send)`` connects it to the channel."""

    def __init__(self, period_s: float = PERIOD_S):
        super().__init__()
        self.period_s = period_s
        self._lines: deque[str] = deque(maxlen=KEEP_LINES)
        self._send: Callable[[str], Awaitable[None]] | None = None
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:  # noqa: BLE001
            return
        for part in line.splitlines() or [""]:
            self._lines.append(part)

    def attach(self, send: Callable[[str], Awaitable[None]]) -> None:
        self._send = send
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._run())

    def detach(self) -> None:
        self._send = None

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self.period_s)
            await self.flush_once()

    async def flush_once(self) -> None:
        if self._send is None or not self._lines:
            return
        messages = pack(list(self._lines))
        first = messages[0]
        # Remove only the lines of the first message, so that a failure keeps the rest.
        count = first.count("\n") + 1
        try:
            await self._send(first)
        except Exception:  # noqa: BLE001 - the file log has the line; try again later
            return
        for _ in range(min(count, len(self._lines))):
            self._lines.popleft()

    async def close_async(self) -> None:
        if self._task is not None:
            self._task.cancel()
