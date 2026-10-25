"""The configuration file of the voice client (DESIGN.md, section 8.5)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from voice_code_common import config as cfg
from voice_code_common.vault import resolve_path

PROJECT = Path(__file__).resolve().parents[2]
CONFIG_FILE = PROJECT / "config" / "config.yaml"
LOG_FILE = PROJECT / ".local_assets" / "logs" / "voice_client.log"
MODELS_DIR = PROJECT / ".local_assets" / "models"
COMPONENTS = ("watchdog", "voice_capture", "segmenter", "transcription", "repair",
              "server_client", "feedback", "downloader")
LANGUAGES = ("en", "pl")

# A change of these keys from the configuration menu applies at once (DESIGN.md, section 8.5).
# The bot reads all other keys from StartValues: a change applies only after Restart bot.
LIVE_PREFIXES = (
    "discord.text_channel_id",
    "discord.command_channel_id",
    "discord.allowed_user_ids",
    "discord.typed_mode",
    "server.reconnect_s",
    "guard.",
    "feedback.narration_interval_s",
    "feedback.status_cooldown_s",
    "watchdog.",
    "logging.levels.",
)


def applies_at_restart(key: str) -> bool:
    return not any(key == p or key.startswith(p) for p in LIVE_PREFIXES)


def _user_ids(value: Any) -> None:
    if not isinstance(value, list) or not value:
        raise cfg.ConfigError('give a list of user IDs, or "*"')
    for item in value:
        if str(item) != "*" and not str(item).isdigit():
            raise cfg.ConfigError(f"'{item}' is not a user ID")


def _model_name(value: Any) -> None:
    if not isinstance(value, str) or not value:
        raise cfg.ConfigError("give the name of a model in the section models")


def _existing_file(value: Any) -> None:
    if not isinstance(value, str) or not resolve(value).is_file():
        raise cfg.ConfigError(f"no such file: {value}")


def _discord_id(value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise cfg.ConfigError("give a Discord ID (a number)")


VALIDATORS = {
    "discord.guild_id": _discord_id,
    "discord.voice_channel_id": _discord_id,
    "discord.text_channel_id": _discord_id,
    "discord.log_channel_id": _discord_id,
    "discord.command_channel_id": _discord_id,
    "discord.allowed_user_ids": _user_ids,
    "discord.typed_mode": cfg.one_of("text", "voice"),
    "server.url": lambda v: None,
    "server.ca_file": _existing_file,
    "server.reconnect_s": cfg.number_range(1),
    "segmenter.frame_ms": cfg.one_of(10, 20, 30),
    "segmenter.vad_aggressiveness": cfg.one_of(0, 1, 2, 3),
    "segmenter.packet_gap_ms": cfg.number_range(20),
    "segmenter.silence_timeout_ms": cfg.number_range(20),
    "segmenter.min_utterance_ms": cfg.number_range(0),
    "segmenter.max_utterance_ms": cfg.number_range(1000),
    "guard.enabled": lambda v: None,
    "guard.phrase": lambda v: None,
    "language.mode": cfg.one_of("single", "multilingual"),
    "language.default": cfg.one_of(*LANGUAGES),
    "transcription.models.en": _model_name,
    "transcription.models.pl": _model_name,
    "transcription.models.multilingual": _model_name,
    "transcription.threads": cfg.number_range(1, 64),
    "repair.enabled": lambda v: None,
    "repair.model": _model_name,
    "repair.max_tokens": cfg.number_range(1),
    "repair.temperature": cfg.number_range(0.0, 0.2),
    "repair.context_tokens": cfg.number_range(256),
    "repair.context_turns": cfg.number_range(0),
    "feedback.voices.en": _model_name,
    "feedback.voices.pl": _model_name,
    "feedback.narration_interval_s": cfg.number_range(1),
    "feedback.status_cooldown_s": cfg.number_range(0),
    "watchdog.heartbeat_s": cfg.number_range(1),
    "watchdog.voice_rejoin_s": cfg.number_range(1),
    **{f"logging.levels.{c}": cfg.log_level for c in COMPONENTS},
    "credentials.vault_home": lambda v: None,
    **{f"credentials.secrets.{n}": cfg.secret_ref
       for n in ("discord_bot_token", "server_user", "server_password")},
}


def load(path: Path = CONFIG_FILE) -> cfg.ConfigFile:
    conf = cfg.ConfigFile(path, VALIDATORS)
    check_models(conf)
    return conf


def check_models(conf: cfg.ConfigFile) -> None:
    models = conf.get("models")
    names = [conf.get(f"transcription.models.{k}") for k in ("en", "pl", "multilingual")]
    names += [conf.get("repair.model"), conf.get("feedback.voices.en"), conf.get("feedback.voices.pl")]
    for name in names:
        entry = models.get(name)
        if not entry or not entry.get("files"):
            raise cfg.ConfigError(f"{conf.path}: the model '{name}' is not in the section models")
        for item in entry["files"]:
            if not isinstance(item, dict) or not str(item.get("url", "")).startswith(("https://", "http://")):
                raise cfg.ConfigError(f"{conf.path}: the model '{name}' has a file without a URL")


def resolve(value: str) -> Path:
    return resolve_path(PROJECT, value)


def user_allowed(conf_value: list, user_id: int | str) -> bool:
    values = [str(v) for v in conf_value]
    return "*" in values or str(user_id) in values
