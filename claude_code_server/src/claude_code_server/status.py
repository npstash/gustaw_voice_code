"""Short status texts about the current activity of Claude (DESIGN.md, section 20.6)."""
from __future__ import annotations

import json
import re
from pathlib import PurePath
from typing import Any

CUT_WORDS = 6


def _name(path: Any) -> str:
    text = str(path or "").strip()
    if not text:
        return "a file"
    return PurePath(text.replace("\\", "/")).name or text


def _words(text: str, count: int) -> str:
    words = re.sub(r"[`*_#>\[\]]", "", text).split()
    return " ".join(words[:count])


def describe_tool(name: str, data: dict[str, Any] | None) -> str:
    """A few words about one tool call, for example "editing config.yaml"."""
    data = data or {}
    if name == "Bash":
        command = _words(str(data.get("command", "")), 4)
        return f"running {command}" if command else "running a command"
    if name in ("Edit", "MultiEdit", "NotebookEdit"):
        return f"editing {_name(data.get('file_path') or data.get('notebook_path'))}"
    if name == "Write":
        return f"writing {_name(data.get('file_path'))}"
    if name == "Read":
        return f"reading {_name(data.get('file_path'))}"
    if name in ("Grep", "Glob"):
        pattern = _words(str(data.get("pattern", "")), 3)
        return f"searching for {pattern}" if pattern else "searching files"
    if name == "WebSearch":
        return "searching the web"
    if name == "WebFetch":
        return "reading a web page"
    if name in ("Task", "Agent"):
        what = _words(str(data.get("description", "")), 4)
        return f"running a subagent: {what}" if what else "running a subagent"
    if name == "TodoWrite":
        return "updating the plan"
    if name.startswith("mcp__"):
        parts = name.split("__")
        return f"using {parts[1] if len(parts) > 1 else name}"
    return f"using {name}"


def approval_line(name: str, data: dict[str, Any] | None) -> str:
    """The log line of an approved action, for example "Approved: Bash git push --force"."""
    data = data or {}
    if name == "Bash":
        detail = str(data.get("command", ""))
    elif "file_path" in data:
        detail = str(data["file_path"])
    elif "url" in data:
        detail = str(data["url"])
    else:
        detail = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    detail = " ".join(detail.split())
    if len(detail) > 300:
        detail = detail[:297] + "..."
    return f"Approved: {name} {detail}".rstrip()


class StatusTracker:
    """Make status texts from the SDK stream. ``update()`` returns a new text or None."""

    def __init__(self) -> None:
        self.text = ""
        self._block = ""
        self._block_sent = False

    def reset(self) -> None:
        self.text = ""
        self._block = ""
        self._block_sent = False

    def _set(self, text: str) -> str | None:
        text = text.strip()
        if not text or text == self.text:
            return None
        self.text = text
        return text

    def tool(self, name: str, data: dict[str, Any] | None) -> str | None:
        return self._set(describe_tool(name, data))

    def retry(self, attempt: Any, maximum: Any) -> str | None:
        if attempt and maximum:
            return self._set(f"the API failed, retry {attempt} of {maximum}")
        return self._set("the API failed, retrying")

    def stream(self, event: dict[str, Any]) -> str | None:
        """Read one raw API stream event."""
        kind = event.get("type")
        if kind == "content_block_start":
            block = event.get("content_block") or {}
            self._block = ""
            self._block_sent = False
            if block.get("type") == "tool_use":
                return self._set(describe_tool(block.get("name", ""), block.get("input")))
            return None
        if kind == "content_block_delta":
            delta = event.get("delta") or {}
            piece = delta.get("thinking") if delta.get("type") == "thinking_delta" else (
                delta.get("text") if delta.get("type") == "text_delta" else None)
            if piece is None or self._block_sent:
                return None
            self._block += piece
            if len(self._block.split()) > CUT_WORDS:
                self._block_sent = True
                return self._set(_words(self._block, CUT_WORDS))
            return None
        if kind == "content_block_stop":
            if not self._block_sent and self._block.strip():
                self._block_sent = True
                return self._set(_words(self._block, CUT_WORDS))
        return None
