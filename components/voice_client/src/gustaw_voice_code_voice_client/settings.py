"""The configuration of the voice client."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


from gustaw_voice_code_voice_client import config as cfg
from gustaw_voice_code_voice_client.agent_client import AgentSettings
from gustaw_voice_code_voice_client.jsontypes import JsonValue
from gustaw_voice_code_voice_client.vault import resolve_path

PROJECT = Path(__file__).resolve().parents[2]
CONFIG_FILE = PROJECT / "config" / "config.yaml"
LOCAL_DIR = PROJECT / ".local_assets"
LOCAL_CONFIG = LOCAL_DIR / "config" / "local.yaml"
LOG_FILE = LOCAL_DIR / "logs" / "voice_client.log"
MODELS_DIR = LOCAL_DIR / "models"
OV_CACHE_DIR = LOCAL_DIR / "ov_cache"
STATE_FILE = LOCAL_DIR / "state" / "agents.json"
COMPONENTS = ("watchdog", "voice_capture", "segmenter", "transcription",
              "server_client", "feedback", "downloader")
LANGUAGES = ("en", "pl")

# A change of these keys from the configuration menu applies at once.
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


def _user_ids(value: JsonValue) -> None:
    if not isinstance(value, list) or not value:
        raise cfg.ConfigError('give a list of user IDs, or "*"')
    for item in value:
        if str(item) != "*" and not str(item).isdigit():
            raise cfg.ConfigError(f"'{item}' is not a user ID")


def _model_name(value: JsonValue) -> None:
    if not isinstance(value, str) or not value:
        raise cfg.ConfigError("give the name of a model in the section models")


def _existing_file(value: JsonValue) -> None:
    if not isinstance(value, str) or not resolve(value).is_file():
        raise cfg.ConfigError(f"no such file: {value}")


def _empty_or_existing_file(value: JsonValue) -> None:
    if value != "":
        _existing_file(value)


def _discord_id(value: JsonValue) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise cfg.ConfigError("give a Discord ID (a number)")


def _text(value: JsonValue) -> None:
    if not isinstance(value, str):
        raise cfg.ConfigError("give a text")


def _name(value: JsonValue) -> None:
    if not isinstance(value, str) or not value.strip():
        raise cfg.ConfigError("give a name")


def _names_map(value: JsonValue) -> None:
    if not isinstance(value, dict) or not all(isinstance(v, str) and v.strip() for v in value.values()):
        raise cfg.ConfigError("give a mapping of agent names to texts, e.g. {opencode: x}")


def agent_settings(get_str: Callable[[str], str], get: Callable[[str], JsonValue]) -> AgentSettings:
    """The settings of a new session from the configuration."""
    def names(key: str) -> dict[str, str]:
        value = get(key)
        return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}
    return AgentSettings(get_str("agents.workspace"), get_str("agents.model"),
                         names("agents.workspaces"), names("agents.models"))


VALIDATORS: dict[str, cfg.Validator] = {
    "discord.guild_id": _discord_id,
    "discord.voice_channel_id": _discord_id,
    "discord.text_channel_id": _discord_id,
    "discord.log_channel_id": _discord_id,
    "discord.command_channel_id": _discord_id,
    "discord.allowed_user_ids": _user_ids,
    "discord.typed_mode": cfg.one_of("text", "voice"),
    "server.url": lambda v: None,
    "server.ca_file": _empty_or_existing_file,
    "server.reconnect_s": cfg.number_range(1),
    "server.client_id": _name,
    "agents.default": _name,
    "agents.workspace": _name,
    "agents.model": _name,
    "agents.workspaces": _names_map,
    "agents.models": _names_map,
    "segmenter.vad_threshold": cfg.number_range(0.1, 0.9),
    "segmenter.silence_timeout_ms": cfg.number_range(100),
    "segmenter.post_speech_ms": cfg.number_range(0, 2000),
    "segmenter.min_utterance_ms": cfg.number_range(0),
    "segmenter.max_utterance_ms": cfg.number_range(1000),
    "guard.enabled": lambda v: None,
    "guard.phrase": lambda v: None,
    "language.default": cfg.one_of(*LANGUAGES),
    "transcription.device": cfg.one_of("GPU", "CPU"),
    "transcription.models.accurate": _model_name,
    "transcription.models.fast": _model_name,
    "transcription.switch_s": cfg.number_range(0, 30),
    "transcription.vocabulary_prompt": _text,
    "vad.model": _model_name,
    "feedback.voices.en": _model_name,
    "feedback.voices.pl": _model_name,
    "feedback.narration_interval_s": cfg.number_range(1),
    "feedback.status_cooldown_s": cfg.number_range(0),
    "watchdog.heartbeat_s": cfg.number_range(1),
    "watchdog.voice_rejoin_s": cfg.number_range(1),
    **{f"logging.levels.{c}": cfg.log_level for c in COMPONENTS},
    "credentials.vault": lambda v: None,
    **{f"credentials.secrets.{n}": cfg.secret_ref
       for n in ("discord_bot_token", "broker_username", "broker_password", "hf_token")},
}

MODEL_KEYS = ("transcription.models.accurate", "transcription.models.fast", "vad.model",
              "feedback.voices.en", "feedback.voices.pl")


def load(path: Path = CONFIG_FILE, local_path: Path | None = LOCAL_CONFIG) -> cfg.ConfigFile:
    """Load the default values and the local values of this machine."""
    conf = cfg.ConfigFile(path, VALIDATORS, local_path=local_path)
    check_models(conf)
    return conf


def check_models(conf: cfg.ConfigFile) -> None:
    """Each model that a key names exists in the section models and has a source."""
    models = conf.section("models")
    for name in (conf.get_str(key) for key in MODEL_KEYS):
        entry = models.get(name)
        if not entry or not isinstance(entry, dict):
            raise cfg.ConfigError(f"{conf.path}: the model '{name}' is not in the section models")
        if "repo" in entry:
            if not str(entry.get("revision", "")).strip():
                raise cfg.ConfigError(f"{conf.path}: the model '{name}' has a repo but no revision")
            continue
        files = entry.get("files")
        if not files or not isinstance(files, list):
            raise cfg.ConfigError(f"{conf.path}: the model '{name}' has no repo and no files")
        for item in files:
            if not isinstance(item, dict) or not str(item.get("url", "")).startswith(("https://", "http://")):
                raise cfg.ConfigError(f"{conf.path}: the model '{name}' has a file without a URL")


def resolve(value: str) -> Path:
    return resolve_path(PROJECT, value)


def ca_file(value: str) -> Path:
    """The certificate of the Agent Broker (server.ca_file). The repository holds none: each machine gives it."""
    if not value:
        raise cfg.ConfigError(f"server.ca_file is empty: give the certificate of the Agent Broker in {LOCAL_CONFIG}")
    return resolve(value)


def user_allowed(conf_value: list[JsonValue], user_id: int | str) -> bool:
    values = [str(v) for v in conf_value]
    return "*" in values or str(user_id) in values
