import importlib
import logging
import ssl
from collections.abc import Mapping
from pathlib import Path

import pytest

from gustaw_voice_code_voice_client import config as cfg
from gustaw_voice_code_voice_client.jsontypes import JsonObject, JsonValue
from gustaw_voice_code_voice_client import logs, tls, vault, gitinfo


# --- configuration -----------------------------------------------------------

SAMPLE = """\
# top comment
server:
  url: https://127.0.0.1:38443   # the server
  reconnect_s: 5
guard:
  enabled: false
  phrase: "do it"
discord:
  allowed_user_ids: ["1", "2"]   # users
segmenter:
  vad_threshold: 0.5           # 0.1-0.9
logging:
  levels:
    segmenter: INFO
"""


def make_config(tmp_path: Path, text: str = SAMPLE, validators: Mapping[str, cfg.Validator] | None = None) -> cfg.ConfigFile:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return cfg.ConfigFile(path, validators)


def test_get_and_items(tmp_path: Path) -> None:
    conf = make_config(tmp_path)
    assert conf.get("server.reconnect_s") == 5
    assert conf.get("discord.allowed_user_ids") == ["1", "2"]
    assert conf.get("missing.key", None) is None
    keys = [k for k, _ in conf.items()]
    assert keys == ["server.url", "server.reconnect_s", "guard.enabled", "guard.phrase",
                    "discord.allowed_user_ids", "segmenter.vad_threshold", "logging.levels.segmenter"]


def test_set_keeps_comments_and_types(tmp_path: Path) -> None:
    conf = make_config(tmp_path)
    conf.set("server.reconnect_s", 7)
    conf.set("guard.enabled", True)
    conf.set("discord.allowed_user_ids", ["3"])
    conf.set("segmenter.vad_threshold", 0.6)
    text = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    assert "# top comment" in text and "# the server" in text and "# 0.1-0.9" in text
    assert "reconnect_s: 7" in text
    assert "allowed_user_ids: [" in text and "# users" in text
    again = cfg.ConfigFile(tmp_path / "config.yaml")
    assert again.get("guard.enabled") is True
    assert again.get("discord.allowed_user_ids") == ["3"]
    assert again.get("segmenter.vad_threshold") == 0.6


def test_set_rejects_wrong_type_and_validator(tmp_path: Path) -> None:
    conf = make_config(tmp_path, validators={"segmenter.vad_threshold": cfg.number_range(0.1, 0.9)})
    with pytest.raises(cfg.ConfigError):
        conf.set("server.reconnect_s", "five")
    with pytest.raises(cfg.ConfigError):
        conf.set("segmenter.vad_threshold", 0.95)
    with pytest.raises(KeyError):
        conf.set("server.nothing", 1)


def test_local_values_replace_defaults_and_take_the_changes(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    make_config(tmp_path)
    local = tmp_path / "state" / "local.yaml"
    local.parent.mkdir()
    local.write_text("# my machine\nserver:\n  reconnect_s: 9   # slower\nold:\n  key: 1\n", encoding="utf-8")
    defaults_before = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    with caplog.at_level("WARNING"):
        conf = cfg.ConfigFile(tmp_path / "config.yaml", local_path=local)
    assert conf.get("server.reconnect_s") == 9                  # the local value
    assert conf.get("guard.phrase") == "do it"                  # a default value
    assert conf.unknown_keys == ["old.key"] and "old.key" in caplog.text
    conf.set("discord.allowed_user_ids", ["3"])
    conf.set("segmenter.vad_threshold", 0.6)
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == defaults_before   # defaults stay
    text = local.read_text(encoding="utf-8")
    assert "# my machine" in text and "# slower" in text and "allowed_user_ids: [" in text
    again = cfg.ConfigFile(tmp_path / "config.yaml", local_path=local)
    assert again.get("discord.allowed_user_ids") == ["3"] and again.get("segmenter.vad_threshold") == 0.6
    assert again.get("server.reconnect_s") == 9


def test_missing_local_file_is_made_at_the_first_change(tmp_path: Path) -> None:
    make_config(tmp_path)
    local = tmp_path / "state" / "config" / "local.yaml"
    conf = cfg.ConfigFile(tmp_path / "config.yaml", local_path=local)
    assert conf.get("server.reconnect_s") == 5 and not local.exists()
    conf.set("guard.enabled", True)
    assert local.read_text(encoding="utf-8").strip() == "guard:\n  enabled: true"


def test_validator_at_load(tmp_path: Path) -> None:
    with pytest.raises(cfg.ConfigError):
        make_config(tmp_path, validators={"guard.phrase": cfg.one_of("go")})


def test_parse_value() -> None:
    assert cfg.parse_value("12", 5) == 12
    assert cfg.parse_value("0.15", 0.0) == 0.15
    assert cfg.parse_value("Yes", False) is True
    assert cfg.parse_value("a, b", ["x"]) == ["a", "b"]
    assert cfg.parse_value("4,5", [1]) == [4, 5]
    assert cfg.parse_value("do it", "go") == "do it"
    with pytest.raises(cfg.ConfigError):
        cfg.parse_value("x", 1)
    with pytest.raises(cfg.ConfigError):
        cfg.parse_value("maybe", True)


def test_log_level_and_secret_ref() -> None:
    cfg.log_level("debug")
    with pytest.raises(cfg.ConfigError):
        cfg.log_level("loud")
    cfg.secret_ref({"entry": "a", "key": "b"})
    cfg.secret_ref({"entry": "", "key": "b", "env": "V"})
    with pytest.raises(cfg.ConfigError):
        cfg.secret_ref({"entry": "a"})
    with pytest.raises(cfg.ConfigError):
        cfg.secret_ref({"entry": "a", "key": "b", "other": "c"})


# --- secrets ------------------------------------------------------------------

def test_fake_secrets() -> None:
    secrets = vault.FakeSecrets({"a": "1"})
    assert secrets.get("a") == "1"
    with pytest.raises(vault.SecretError):
        secrets.get("b")


def test_open_secrets_from_the_environment_removes_the_variables() -> None:
    environ = {"V_USER": "u", "V_PW": "p", "OTHER": "x"}
    credentials: JsonObject = {"vault": "", "vaultkeeper": "", "secrets": {
        "user": {"entry": "", "key": "username", "env": "V_USER"},
        "pw": {"entry": "", "key": "password", "env": "V_PW"}}}
    secrets = vault.open_secrets(Path("."), credentials, environ=environ)
    assert (secrets.get("user"), secrets.get("pw")) == ("u", "p")
    assert environ == {"OTHER": "x"}                    # the child processes do not get the secrets
    with pytest.raises(vault.SecretError):
        secrets.get("other")


def test_open_secrets_only_the_given_names() -> None:
    credentials: JsonObject = {"vault": "", "secrets": {
        "user": {"entry": "", "key": "username", "env": "V_USER"},
        "token": {"entry": "", "key": "token", "env": "V_TOKEN"}}}
    secrets = vault.open_secrets(Path("."), credentials, ["token"], environ={"V_TOKEN": "t"})
    assert secrets.get("token") == "t"
    with pytest.raises(vault.SecretError, match="V_TOKEN|V_USER"):
        vault.open_secrets(Path("."), credentials, environ={"V_TOKEN": "t"})     # V_USER is missing


def test_open_secrets_from_vaultkeeper_needs_its_socket(tmp_path: Path) -> None:
    credentials: JsonObject = {"vault": "vault-x", "vaultkeeper": str(tmp_path / "missing.sock"),
                               "secrets": {"user": {"entry": "API 01", "key": "username"}}}
    with pytest.raises(vault.SecretError):
        vault.open_secrets(tmp_path, credentials)


def test_secrets_proxy_is_a_copy_of_the_reference_code() -> None:
    from gustaw_voice_code_voice_client import dependencies, secrets_proxy
    maya_agent_kit = dependencies.find("maya-agent-kit", Path(__file__).resolve().parents[1])
    reference = (maya_agent_kit / "tools" / "auth" / "src" / "secrets_proxy.py").read_text(encoding="utf-8")
    assert Path(secrets_proxy.__file__).read_text(encoding="utf-8") == reference


def test_dependencies_is_a_copy_of_the_reference_code() -> None:
    from gustaw_voice_code_voice_client import dependencies
    maya_agent_kit = dependencies.find("maya-agent-kit", Path(__file__).resolve().parents[1])
    reference = (maya_agent_kit / "rules" / "submodule-dependencies.py").read_text(encoding="utf-8")
    assert Path(dependencies.__file__).read_text(encoding="utf-8") == reference


def test_resolve_path(tmp_path: Path) -> None:
    assert vault.resolve_path(tmp_path, "x/y") == (tmp_path / "x" / "y").resolve()
    assert vault.resolve_path(tmp_path, str(tmp_path)) == tmp_path


def test_vault_secrets_with_a_real_vault(tmp_path: Path) -> None:
    from gustaw_voice_code_voice_client import secrets_proxy
    tool = vault.find("maya-agent-kit", Path(__file__).resolve().parents[1]) / "tools" / "auth"
    get_credential = secrets_proxy.load_get_credential(tool)
    credstore = importlib.import_module("credstore")     # load_get_credential put the vault tool on the path
    home = tmp_path / "vault-home"
    home.mkdir()
    store = credstore.Store(home, passphrase="test passphrase")
    store.create_vault()
    (home / "credentials.json").write_text("{}", encoding="utf-8")
    store = credstore.Store(home, passphrase="test passphrase")
    store.set_system("API 01", secrets={"username": "u", "password": "p"})
    store.enrol("test", None)                     # a plain clone key opens the vault from now on
    refs = secrets_proxy.parse_refs({"user": {"entry": "API 01", "key": "username"},
                                     "pw": {"entry": "API 01", "key": "password"}})
    secrets = vault.ProxySecrets(secrets_proxy.VaultSecrets(refs, home, get_credential))
    assert secrets.get("user") == "u" and secrets.get("pw") == "p"
    with pytest.raises(vault.SecretError):
        secrets_proxy.VaultSecrets(secrets_proxy.parse_refs({"x": {"entry": "nothing", "key": "k"}}), home,
                                   get_credential)


# --- logging ------------------------------------------------------------------

def test_log_lines_and_levels(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "part.log"
    logs.setup({"segmenter": "INFO", "transcription": "DEBUG"}, log_file)
    logs.get("segmenter").debug("hidden")
    logs.get("segmenter").info("start of utterance")
    logs.get("transcription").debug("shown")
    logs.set_level("segmenter", "debug")
    logs.get("segmenter").debug("now shown")
    for handler in logging.getLogger(logs.ROOT).handlers:
        handler.flush()
    lines = log_file.read_text(encoding="utf-8").splitlines()
    # The file gets all lines, at each level setting.
    assert [line.split(" ", 2)[2] for line in lines] == [
        "DEBUG segmenter hidden", "INFO segmenter start of utterance", "DEBUG transcription shown",
        "DEBUG segmenter now shown"]
    assert logs.levels_now(["segmenter", "transcription"]) == {"segmenter": "DEBUG", "transcription": "DEBUG"}
    with pytest.raises(ValueError):
        logs.set_level("segmenter", "LOUD")
    logs.setup({}, None)


class _Collector(logging.Handler):
    def __init__(self, records: list[logging.LogRecord]) -> None:
        super().__init__()
        self.records = records

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_level_applies_only_to_level_handlers() -> None:
    logs.setup({"segmenter": "INFO"}, None, ["segmenter"])
    everything: list[logging.LogRecord] = []
    by_level: list[logging.LogRecord] = []
    h1, h2 = _Collector(everything), _Collector(by_level)
    logs.add_handler(h1)
    logs.add_handler(h2, by_level=True)
    try:
        logs.get("segmenter").debug("detail")
        logs.get("segmenter").info("result")
        logs.set_level("segmenter", "WARNING")
        logs.get("segmenter").info("later result")
    finally:
        logs.remove_handler(h1)
        logs.remove_handler(h2)
        logs.setup({}, None)
    assert [r.getMessage() for r in everything] == ["detail", "result", "later result"]
    assert [r.getMessage() for r in by_level] == ["result"]


# --- messages -----------------------------------------------------------------

# --- facts --------------------------------------------------------------------

def test_git_commit_and_memory() -> None:
    commit = gitinfo.git_commit(Path(__file__).parent)
    assert commit == "unknown" or len(commit) == 12
    assert gitinfo.uptime_s() >= 0
    mem = gitinfo.free_memory_mb()
    assert mem is None or mem > 0


def test_version_from_image(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUSTAW_VOICE_CODE_COMMIT", "0123456789abcdef")
    monkeypatch.setenv("GUSTAW_VOICE_CODE_COMMIT_DATE", "2026-10-28T10:00:00+01:00")
    monkeypatch.setenv("GUSTAW_VOICE_CODE_COMMIT_SUBJECT", "x" * 100)
    assert gitinfo.version(Path(__file__).parent) == f"0123456789ab 2026-10-28T10:00:00+01:00 {'x' * 80}"


def test_version_from_git(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GUSTAW_VOICE_CODE_COMMIT", "GUSTAW_VOICE_CODE_COMMIT_DATE", "GUSTAW_VOICE_CODE_COMMIT_SUBJECT"):
        monkeypatch.delenv(name, raising=False)
    text = gitinfo.version(Path(__file__).parent)
    assert text == "unknown unknown" or len(text.split(" ", 2)[0]) == 12


def test_public_context_checks_certificates() -> None:
    context = tls.public_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def test_start_values_keep_restart_keys(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("a:\n  live: 1\n  fixed: 2\nm:\n  x: [1, 2]\n", encoding="utf-8")
    conf = cfg.ConfigFile(path)
    values = cfg.StartValues(conf, lambda key: not key.startswith("a.live"))
    conf.set("a.live", 10)
    conf.set("a.fixed", 20)
    conf.set("m.x", [3])
    assert values.get("a.live") == 10                   # applies at once
    assert values.get("a.fixed") == 2                   # the start value until a restart
    assert values.get("m") == {"x": [1, 2]} and values.section("m") == {"x": [1, 2]}
    assert values.get("nothing", None) is None
    assert cfg.ConfigFile(path).get("a.fixed") == 20     # the file has the new value
