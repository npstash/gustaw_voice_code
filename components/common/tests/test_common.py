import asyncio
import json
import logging
import re
import ssl
import uuid
from collections.abc import AsyncIterator, Mapping
from pathlib import Path

import pytest
from aiohttp import web, ClientSession, TCPConnector

from voice_code_common import config as cfg
from voice_code_common.jsontypes import JsonValue
from voice_code_common import certtool, logs, messages, sse, tls, vault, gitinfo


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
    with pytest.raises(cfg.ConfigError):
        cfg.secret_ref({"entry": "a"})


# --- secrets ------------------------------------------------------------------

def test_fake_secrets() -> None:
    secrets = vault.FakeSecrets({"a": "1"})
    assert secrets.get("a") == "1"
    with pytest.raises(vault.SecretError):
        secrets.get("b")


def test_vault_find_gives_a_secret_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from voice_code_common import dependencies
    real = dependencies.roots   # the search goes up to the roots above; tmp_path can be in a repository
    monkeypatch.setattr(dependencies, "roots", lambda start=None: (r for r in real(start) if r == tmp_path))
    (tmp_path / "dependencies.txt").write_text("[maya-agent-kit]\n../nothing\n", encoding="utf-8")
    with pytest.raises(vault.SecretError, match="maya-agent-kit is not found"):
        vault.vault_tool(tmp_path)


def test_from_config_finds_the_vault_by_its_name(tmp_path: Path) -> None:
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "dependencies.txt").write_text("[maya-agent-kit]\n../maya\n[vault-x]\n../vault-x\n", encoding="utf-8")
    for name in ("maya", "vault-x"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "README.md").write_text("x", encoding="utf-8")
    secrets = vault.from_config(tmp_path / "p" / "c", {"vault": "vault-x", "secrets": {}})
    assert secrets.vault_home == tmp_path / "vault-x" and secrets.tool_dir == tmp_path / "maya" / "tools" / "auth"


def test_dependencies_is_a_copy_of_the_reference_code() -> None:
    from voice_code_common import dependencies
    maya_agent_kit = dependencies.find("maya-agent-kit", Path(__file__).resolve().parents[1])
    reference = (maya_agent_kit / "rules" / "submodule-dependencies.py").read_text(encoding="utf-8")
    assert Path(dependencies.__file__).read_text(encoding="utf-8") == reference


def test_resolve_path(tmp_path: Path) -> None:
    assert vault.resolve_path(tmp_path, "x/y") == (tmp_path / "x" / "y").resolve()
    assert vault.resolve_path(tmp_path, str(tmp_path)) == tmp_path


def test_vault_secrets_with_a_real_vault(tmp_path: Path) -> None:
    credstore = vault.load_credstore()
    home = tmp_path / "vault-home"
    home.mkdir()
    store = credstore.Store(home, passphrase="test passphrase")
    store.create_vault()
    (home / "credentials.json").write_text("{}", encoding="utf-8")
    store = credstore.Store(home, passphrase="test passphrase")
    store.set_system("API 01", secrets={"username": "u", "password": "p"})
    store.enrol("test", None)                     # a plain clone key opens the vault from now on
    secrets = vault.VaultSecrets(home, {"user": {"entry": "API 01", "key": "username"},
                                         "pw": {"entry": "API 01", "key": "password"}}).open()
    assert secrets.get("user") == "u" and secrets.get("pw") == "p"
    with pytest.raises(vault.SecretError):
        vault.VaultSecrets(home, {"x": {"entry": "nothing", "key": "k"}}).open()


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

def test_messages_validate() -> None:
    cid = str(uuid.uuid4())
    messages.validate("CommandRequest", {"id": cid, "text": "hi", "mode": "voice"})
    messages.validate("CommandRequest", {"id": cid, "text": "hi"})
    with pytest.raises(messages.MessageError):
        messages.validate("CommandRequest", {"id": "not-a-uuid", "text": "hi"})
    with pytest.raises(messages.MessageError):
        messages.validate("CommandRequest", {"id": cid, "text": ""})
    with pytest.raises(messages.MessageError):
        messages.validate("CommandRequest", {"id": cid, "text": "x", "extra": 1})
    messages.validate_event("reply", {"command_id": cid, "message": "ok", "language": "pl"})
    messages.validate_event("notice", {"kind": "lifecycle", "command_id": None, "text": "New session"})
    with pytest.raises(messages.MessageError):
        messages.validate_event("status", {"kind": "other", "text": "x"})
    with pytest.raises(messages.MessageError):
        messages.validate_event("bogus", {})
    assert messages.error_body("busy", "working") == {"error": "busy", "message": "working"}


def test_schema_is_the_schema_of_the_design() -> None:
    design = Path(__file__).resolve().parents[3] / "sdd" / "DESIGN.md"
    if not design.is_file():
        pytest.skip("no design file")
    import re
    block = re.search(r"### [0-9.]+ Message schemas.*?```json\n(.*?)```", design.read_text(encoding="utf-8"), re.S)
    assert block is not None
    assert json.loads(block.group(1)) == messages.schema()


# --- SSE ----------------------------------------------------------------------

def test_sse_round_trip() -> None:
    data = sse.encode("reply", {"message": "zażółć"}) + sse.COMMENT + sse.encode("state", {"state": "idle"})
    decoder = sse.Decoder()
    text = data.decode("utf-8")
    events: list[tuple[str, JsonValue]] = []
    for i in range(0, len(text), 7):   # split inside lines
        events += decoder.feed(text[i:i + 7])
    assert events == [("reply", {"message": "zażółć"}), ("state", {"state": "idle"})]


def test_sse_split_in_multibyte_characters() -> None:
    data = sse.encode("reply", {"message": "zażółć gęślą jaźń"})

    class Content:
        async def iter_any(self) -> AsyncIterator[bytes]:
            for i in range(0, len(data), 3):
                yield data[i:i + 3]

    async def collect() -> list[tuple[str, JsonValue]]:
        return [e async for e in sse.read_events(Content())]

    assert asyncio.run(collect()) == [("reply", {"message": "zażółć gęślą jaźń"})]


# --- TLS and certificate tool --------------------------------------------------

def test_tls_pair_and_key_file_removed(tmp_path: Path) -> None:
    cert_pem, key_pem = certtool.make_key_pair(days=2)
    cert = tmp_path / "server.crt"
    cert.write_bytes(cert_pem)
    scratch = tmp_path / "tls"
    server_ctx = tls.server_context(cert, key_pem, scratch)
    assert list(scratch.iterdir()) == []
    client_ctx = tls.client_context(cert)
    assert client_ctx.verify_mode == ssl.CERT_REQUIRED and not client_ctx.check_hostname

    async def scenario() -> tuple[str, bool]:
        async def hello(request: web.Request) -> web.Response:
            return web.Response(text="ok")

        app = web.Application()
        app.router.add_get("/", hello)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=server_ctx)
        await site.start()
        assert runner.addresses
        port = runner.addresses[0][1]
        try:
            async with ClientSession(connector=TCPConnector(ssl=client_ctx)) as session:
                async with session.get(f"https://127.0.0.1:{port}/") as resp:
                    ok = await resp.text()
            other_pem, _ = certtool.make_key_pair(days=2)
            other = tmp_path / "other.crt"
            other.write_bytes(other_pem)
            failed = False
            try:
                async with ClientSession(connector=TCPConnector(ssl=tls.client_context(other))) as session:
                    await session.get(f"https://127.0.0.1:{port}/")
            except Exception:
                failed = True
            return ok, failed
        finally:
            await runner.cleanup()

    ok, failed = asyncio.run(scenario())
    assert ok == "ok"
    assert failed, "a client with another certificate must not connect"


def test_certtool_writes_key_to_vault(tmp_path: Path) -> None:
    credstore = vault.load_credstore()
    home = tmp_path / "vault-home"
    home.mkdir()
    credstore.Store(home, passphrase="pw").create_vault()
    (home / "credentials.json").write_text("{}", encoding="utf-8")
    credstore.Store(home, passphrase="pw").enrol("test", None)
    cert = tmp_path / "out" / "server.crt"
    assert certtool.main(["--vault-home", str(home), "--cert", str(cert), "--entry", "TLS test"]) == 0
    key = credstore.Store(home).get_credential("TLS test").secrets()["private_key"]
    assert key.startswith("-----BEGIN PRIVATE KEY-----")
    assert "PRIVATE" not in (home / "credentials.json").read_text(encoding="utf-8")
    tls.server_context(cert, key, tmp_path / "scratch")


def test_committed_certificate_is_valid() -> None:
    from cryptography import x509
    conf = cfg.ConfigFile(certtool.CONFIG_FILE, certtool.VALIDATORS)
    crt = vault.resolve_path(certtool.PROJECT, conf.get_str("cert.file"))
    if not crt.is_file():
        pytest.skip("no committed certificate yet")
    x509.load_pem_x509_certificate(crt.read_bytes())
    tls.client_context(crt)


# --- facts --------------------------------------------------------------------

def test_git_commit_and_memory() -> None:
    commit = gitinfo.git_commit(Path(__file__).parent)
    assert commit == "unknown" or len(commit) == 12
    assert gitinfo.uptime_s() >= 0
    mem = gitinfo.free_memory_mb()
    assert mem is None or mem > 0


def test_version_from_image(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOICE_CODE_COMMIT", "0123456789abcdef")
    monkeypatch.setenv("VOICE_CODE_COMMIT_DATE", "2026-10-28T10:00:00+01:00")
    monkeypatch.setenv("VOICE_CODE_COMMIT_SUBJECT", "x" * 100)
    assert gitinfo.version(Path(__file__).parent) == f"0123456789ab 2026-10-28T10:00:00+01:00 {'x' * 80}"


def test_version_from_git(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VOICE_CODE_COMMIT", "VOICE_CODE_COMMIT_DATE", "VOICE_CODE_COMMIT_SUBJECT"):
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
