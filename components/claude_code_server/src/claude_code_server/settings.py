"""The configuration file of the Claude server (DESIGN.md, section 8.5)."""
from __future__ import annotations

from pathlib import Path

from voice_code_common import config as cfg
from voice_code_common.jsontypes import JsonValue

PROJECT = Path(__file__).resolve().parents[2]
CONFIG_FILE = PROJECT / "config" / "config.yaml"
LOCAL_CONFIG = PROJECT / ".local_assets" / "config" / "local.yaml"
LOG_FILE = PROJECT / ".local_assets" / "logs" / "server.log"
COMPONENTS = ("api", "claude_session", "watchdog")
LANGUAGES = ("en", "pl")

# A change of these keys applies only after a restart of the server (DESIGN.md, section 8.5).
# The server reads them from StartValues. A change of the other keys applies at once.
# An entry that ends with a dot is a section. The other entries are full keys.
RESTART_PREFIXES = (
    "listen.",
    "credentials.",
    "claude.permission_mode",
    "server.workspace_root",
)


def _languages(value: JsonValue) -> None:
    if not isinstance(value, list) or not value or any(v not in LANGUAGES for v in value):
        raise cfg.ConfigError(f"give a list with items from: {', '.join(LANGUAGES)}")


def _backoff(value: JsonValue) -> None:
    if not isinstance(value, list) or not value or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 for v in value):
        raise cfg.ConfigError("give a list of seconds, for example 1, 5, 30")


def _non_empty_string(value: JsonValue) -> None:
    if not isinstance(value, str) or not value.strip():
        raise cfg.ConfigError("give a non-empty text")


def _port(value: JsonValue) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 65535:
        raise cfg.ConfigError("give an integer from 0 to 65535")


VALIDATORS: dict[str, cfg.Validator] = {
    "listen.host": _non_empty_string,
    "listen.port": _port,
    "server.reply_replay_s": cfg.number_range(0),
    "server.workspace_root": _non_empty_string,
    "server.session_close_grace_s": cfg.number_range(0),
    "claude.git_credentials": cfg.secret_ref,
    "claude.permission_mode": cfg.one_of("default", "acceptEdits", "plan", "bypassPermissions",
                                         "dontAsk", "auto"),
    "claude.voice_mode_prefix": lambda v: None,
    "claude.model": lambda v: None,
    "claude.effort": cfg.one_of("low", "medium", "high", "xhigh", "max"),
    "claude.silence_restart_s": cfg.number_range(1),
    "language.supported": _languages,
    "language.default": cfg.one_of(*LANGUAGES),
    "language.threshold": cfg.number_range(0.0, 1.0),
    "watchdog.heartbeat_s": cfg.number_range(1),
    "watchdog.claude_restart_backoff_s": _backoff,
    "watchdog.claude_max_restarts": cfg.number_range(1),
    **{f"logging.levels.{c}": cfg.log_level for c in COMPONENTS},
    "credentials.vault": lambda v: None,
    **{f"credentials.secrets.{n}": cfg.secret_ref
       for n in ("claude_code_token",)},
}


def load(path: Path = CONFIG_FILE, local_path: Path | None = LOCAL_CONFIG) -> cfg.ConfigFile:
    """Load the default values and the local values of this machine (REQ-101)."""
    return cfg.ConfigFile(path, VALIDATORS, local_path=local_path)


def applies_at_restart(key: str) -> bool:
    """Tell if the process keeps the start value of this key until it restarts.

    The result is true for a key in RESTART_PREFIXES and for a section that contains such a key.
    """
    return any(
        p.startswith(key + ".") or (key.startswith(p) if p.endswith(".") else key == p)
        for p in RESTART_PREFIXES)


def resolve(value: str) -> Path:
    from voice_code_common.vault import resolve_path
    return resolve_path(PROJECT, value)
