"""The event stream of the server (DESIGN.md, sections 12.4 and 20.9).

The hub sends each event to all connected clients. It keeps only the
current state and the last reply. It keeps no other events.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from voice_code_common import messages


@dataclass
class LastReply:
    body: dict
    ready_at: float
    sent: bool = False


@dataclass(eq=False)
class Subscriber:
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=1000))


class EventHub:
    def __init__(self, replay_s: Callable[[], float], clock: Callable[[], float] = time.monotonic):
        self._replay_s = replay_s
        self._clock = clock
        self._subscribers: set[Subscriber] = set()
        self.state = "stopped"
        self.last_reply: LastReply | None = None

    @property
    def client_count(self) -> int:
        return len(self._subscribers)

    def subscribe(self) -> Subscriber:
        """Add a client. Its queue starts with the state and, if recent and not sent, the last reply."""
        sub = Subscriber()
        sub.queue.put_nowait(("state", {"state": self.state}))
        reply = self.last_reply
        if reply is not None and not reply.sent and self._clock() - reply.ready_at <= self._replay_s():
            sub.queue.put_nowait(("reply", reply.body))
        self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: Subscriber) -> None:
        self._subscribers.discard(sub)

    def publish(self, event: str, body: dict) -> None:
        messages.validate_event(event, body)
        if event == "state":
            if body["state"] == self.state:
                return
            self.state = body["state"]
        if event == "reply":
            self.last_reply = LastReply(body, self._clock())
        for sub in list(self._subscribers):
            try:
                sub.queue.put_nowait((event, body))
            except asyncio.QueueFull:
                self._subscribers.discard(sub)

    def mark_sent(self, body: dict) -> None:
        """A client got the reply: do not send it again at the next connection."""
        if self.last_reply is not None and self.last_reply.body is body:
            self.last_reply.sent = True

    # Short forms.

    def set_state(self, state: str) -> None:
        self.publish("state", {"state": state})

    def status(self, text: str, kind: str = "activity") -> None:
        self.publish("status", {"kind": kind, "text": text})

    def reply(self, command_id: str, message: str, language: str) -> None:
        self.publish("reply", {"command_id": command_id, "message": message, "language": language})

    def notice(self, kind: str, text: str, command_id: str | None = None) -> None:
        self.publish("notice", {"kind": kind, "command_id": command_id, "text": text})

    def log(self, component: str, level: str, time: str, message: str) -> None:
        self.publish("log", {"component": component, "level": level, "time": time, "message": message})
