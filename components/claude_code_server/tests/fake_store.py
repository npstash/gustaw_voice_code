"""A fake session store of Claude Code."""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from claude_code_server.catalogue import ChatInfo, ChatNotFoundError, ChatStoreError

T0 = datetime(2026, 11, 16, 10, 0, 0, tzinfo=UTC)


class FakeChatStore:
    """A ChatStore in memory. The same contract as SdkChatStore."""

    def __init__(self) -> None:
        self.chats: dict[str, ChatInfo] = {}
        self.tags_written: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.tag_error: ChatStoreError | None = None
        self.delete_error: ChatStoreError | None = None
        self.delete_gate: asyncio.Event | None = None      # delete_chat waits for this event

    def add(self, cwd: Path | str, *, tag: str | None = None, title: str | None = "a chat",
            modified: datetime = T0, created: datetime | None = T0, chat_id: str | None = None) -> str:
        chat_id = chat_id or str(uuid.uuid4())
        self.chats[chat_id] = ChatInfo(session_id=chat_id, cwd=str(cwd), tag=tag, title=title,
                                       created_at=created, last_modified=modified)
        return chat_id

    async def list_chats(self) -> list[ChatInfo]:
        return list(self.chats.values())

    async def get_chat(self, session_id: str) -> ChatInfo | None:
        return self.chats.get(session_id)

    async def tag_chat(self, session_id: str, tag: str) -> None:
        if self.tag_error is not None:
            raise self.tag_error
        chat = self.chats.get(session_id)
        if chat is None:
            raise ChatNotFoundError(session_id)
        self.chats[session_id] = replace(chat, tag=tag)
        self.tags_written.append((session_id, tag))

    async def delete_chat(self, session_id: str) -> None:
        if self.delete_gate is not None:
            await self.delete_gate.wait()
        if self.delete_error is not None:
            raise self.delete_error
        if self.chats.pop(session_id, None) is not None:
            self.deleted.append(session_id)
