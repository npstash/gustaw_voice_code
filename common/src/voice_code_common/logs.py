"""Log lines with time, level, component and message. Each component has its own level.

Each component is a logger ``voice_code.<component>``. Use ``get(component)``.
"""
from __future__ import annotations

import logging
import logging.handlers
from collections.abc import Iterable, Mapping
from pathlib import Path

ROOT = "voice_code"
LEVELS = ("ERROR", "WARNING", "INFO", "DEBUG")
FORMAT = "%(asctime)s %(levelname)s %(component)s %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class _ComponentFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        name = record.name
        record.component = name[len(ROOT) + 1:] if name.startswith(ROOT + ".") else name
        return True


def formatter() -> logging.Formatter:
    return logging.Formatter(FORMAT, DATE_FORMAT)


def get(component: str) -> logging.Logger:
    return logging.getLogger(f"{ROOT}.{component}")


def level_number(level: str) -> int:
    name = str(level).upper()
    if name not in LEVELS:
        raise ValueError(f"unknown log level '{level}'")
    return logging.getLevelName(name)


def set_level(component: str, level: str) -> None:
    get(component).setLevel(level_number(level))


def add_handler(handler: logging.Handler) -> None:
    """Send the lines of all components to one more destination."""
    handler.setFormatter(formatter())
    handler.addFilter(_ComponentFilter())
    logging.getLogger(ROOT).addHandler(handler)


def remove_handler(handler: logging.Handler) -> None:
    logging.getLogger(ROOT).removeHandler(handler)


def setup(levels: Mapping[str, str], log_file: Path | None, components: Iterable[str] = ()) -> None:
    """Set the level of each component and open the log file.

    The file rotates at 5 MB and keeps 5 old files.
    """
    root = logging.getLogger(ROOT)
    root.setLevel(logging.DEBUG)
    root.propagate = False
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    for component in set(components) | set(levels):
        set_level(component, levels.get(component, "INFO"))
    if log_file is not None:
        log_file = Path(log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        add_handler(logging.handlers.RotatingFileHandler(
            log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"))


def levels_now(components: Iterable[str]) -> dict[str, str]:
    return {c: logging.getLevelName(get(c).getEffectiveLevel()) for c in components}
