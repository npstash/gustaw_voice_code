"""The messages between a client and the Claude server (DESIGN.md, section 20.10).

The schema file messages.schema.json is a copy of the schema in the design.
A message that does not agree with its schema is an error.
"""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError

EVENT_SCHEMAS = {
    "state": "StateEvent",
    "status": "StatusEvent",
    "reply": "ReplyEvent",
    "notice": "NoticeEvent",
    "log": "LogEvent",
}


class MessageError(ValueError):
    """A message does not agree with its schema."""


@lru_cache(maxsize=1)
def schema() -> dict:
    text = resources.files(__package__).joinpath("messages.schema.json").read_text(encoding="utf-8")
    return json.loads(text)


@lru_cache(maxsize=None)
def _validator(name: str) -> Draft202012Validator:
    root = schema()
    if name not in root["$defs"]:
        raise KeyError(f"unknown message '{name}'")
    sub = {"$schema": root["$schema"], "$defs": root["$defs"], "$ref": f"#/$defs/{name}"}
    return Draft202012Validator(sub, format_checker=FormatChecker())


def validate(name: str, message: Any) -> Any:
    """Check a message against its schema. Return the message."""
    try:
        _validator(name).validate(message)
    except ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "message"
        raise MessageError(f"{name}: {where}: {exc.message}") from None
    return message


def validate_event(event: str, body: Any) -> Any:
    if event not in EVENT_SCHEMAS:
        raise MessageError(f"unknown event type '{event}'")
    return validate(EVENT_SCHEMAS[event], body)


def error_body(error: str, message: str) -> dict:
    return validate("ErrorResponse", {"error": error, "message": message})
