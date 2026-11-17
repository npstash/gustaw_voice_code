"""The messages of the agent API of the Claude server (DESIGN.md, section 8.3).

The schema is the file messages.schema.json of the Agent Broker. This project keeps no copy.
The file is in the Agent Broker folder that dependencies.txt finds. If the folder is missing,
run setup.sh.
The search starts in the folder that set_start gives, then in the folder of this module, then
in the current folder. A part gives the folder of its project to set_start at its start.
A message that does not agree with its schema is an error.
"""
from __future__ import annotations

import datetime
import json
import re
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

from . import dependencies
from .jsontypes import JsonObject

BROKER = "gustaw_agent_broker"
SCHEMA_PATH = Path("components") / "client" / "src" / "agent_broker_client" / "messages.schema.json"

# SSE event type -> name of the message of the agent API. The server sends `session`, never `agent`.
EVENT_SCHEMAS = {
    "state": "AgentApiStateEvent",
    "status": "AgentApiStatusEvent",
    "reply": "AgentApiReplyEvent",
    "notice": "AgentApiNoticeEvent",
    "log": "AgentApiLogEvent",
}


class MessageError(ValueError):
    """A message does not agree with its schema."""


class SchemaNotFoundError(MessageError):
    """The schema file of the Agent Broker is not found."""


_start: Path | None = None


def set_start(folder: Path) -> None:
    """Set the folder where the search for the Agent Broker starts: the folder of the project.

    Without this call, the search starts in the folder of this module, then in the current folder.
    The folder of this module is not in the project when this package is installed into a venv.
    """
    global _start
    _start = Path(folder)
    schema.cache_clear()
    _validator.cache_clear()


def _starts() -> list[Path]:
    """The start folders of the search, in the order of the search, each folder one time."""
    starts: list[Path] = []
    for folder in (_start, Path(__file__).parent, Path.cwd()):
        if folder is not None and folder.resolve() not in starts:
            starts.append(folder.resolve())
    return starts


def schema_file() -> Path:
    """The schema file in the Agent Broker folder. Raise SchemaNotFoundError if it is missing."""
    errors: list[str] = []
    for start in _starts():
        try:
            folder = dependencies.find(BROKER, start=start)
        except dependencies.DependencyError as exc:
            errors.append(str(exc))
            continue
        file = folder / SCHEMA_PATH
        if file.is_file():
            return file
        errors.append(f"{file} is missing")
    raise SchemaNotFoundError(
        f"the Agent Broker ({BROKER}) is not found: run setup.sh to check out the repositories. "
        + " | ".join(errors))


@lru_cache(maxsize=1)
def schema() -> JsonObject:
    root: JsonObject = json.loads(schema_file().read_text(encoding="utf-8"))
    return root


DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]([01]\d|2[0-3]):[0-5]\d:([0-5]\d|60)(\.\d+)?([Zz]|[+-]([01]\d|2[0-3]):[0-5]\d)",
    re.ASCII)


def is_date_time(value: object) -> bool:
    """True for an RFC 3339 date and time (format ``date-time``). Other types pass.

    jsonschema checks ``date-time`` only with an extra package. This function replaces it.
    It applies the same rule as the client library of the Agent Broker. Second 60 is a leap second.
    """
    if not isinstance(value, str):
        return True
    match = DATE_TIME.fullmatch(value)
    if match is None:
        return False
    text = value.upper().replace("Z", "+00:00")
    if match.group(2) == "60":
        text = text[:17] + "59" + text[19:]
    try:
        datetime.datetime.fromisoformat(text)
    except ValueError:
        return False
    return True


def _format_checker() -> FormatChecker:
    checker = FormatChecker()
    checker.checks("date-time")(is_date_time)
    return checker


@lru_cache(maxsize=None)
def _validator(name: str) -> Draft202012Validator:
    root = schema()
    defs = root["$defs"]
    if not isinstance(defs, dict) or name not in defs:
        raise KeyError(f"unknown message '{name}'")
    sub: JsonObject = {"$schema": root["$schema"], "$defs": defs, "$ref": f"#/$defs/{name}"}
    return Draft202012Validator(sub, format_checker=_format_checker())


def validate[T](name: str, message: T) -> T:
    """Check a message against its schema. Return the message."""
    try:
        _validator(name).validate(message)
    except ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "message"
        raise MessageError(f"{name}: {where}: {exc.message}") from None
    return message


def event_message_name(event: str) -> str:
    """The name of the agent-API message for an SSE event type, e.g. 'reply' gives 'AgentApiReplyEvent'."""
    if event not in EVENT_SCHEMAS:
        raise MessageError(f"unknown event type '{event}'")
    return EVENT_SCHEMAS[event]


def validate_event[T](event: str, body: T) -> T:
    """Check the body of an event of the agent API. `event` is the SSE event type."""
    return validate(event_message_name(event), body)


def error_body(error: str, message: str) -> JsonObject:
    return validate("ErrorResponse", {"error": error, "message": message})
