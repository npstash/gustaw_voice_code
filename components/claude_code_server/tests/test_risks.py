"""Reproduction tests of the open risks of step 2 (sdd/TODO.md, "Open points of step 2").

Each test asserts the correct behaviour. It fails today, thus it has ``xfail(strict=True)``
(owner decision R1b). After a fix, the test passes and the strict mark fails the run. Then remove the mark.
The test of the user settings of Claude Code has the marks ``target`` and ``target_claude`` (DESIGN.md, section 9.4).
It has no xfail mark: it passed with Claude Code 2.1.281. Run it with ``run.sh test -m target``.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, ResultMessage

from claude_code_server import workspace as workspace_module
from claude_code_server.catalogue import Catalogue, ChatStoreError, decode_tag
from voice_code_common import vault

from fake_store import T0, FakeChatStore
from test_session import Rig, run, settle

COMPONENT = Path(__file__).resolve().parents[1]
VAULT = "vault-voice_code"
SYSTEM = "Claude Code voice_code 01"
TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
# Credentials of the environment that Claude Code uses before the OAuth token of the vault.
OTHER_CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_REFRESH_TOKEN")


@pytest.fixture(autouse=True)
def own_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The clone of the system is a folder of the test, so that tmp_path is not in it."""
    (tmp_path / ".git").mkdir()
    clone = tmp_path / "system-clone"
    clone.mkdir()
    monkeypatch.setattr(workspace_module, "OWN_CLONE", clone)
    return clone


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "workspaces"
    folder.mkdir()
    return folder.resolve()


def make(store: FakeChatStore, root: Path) -> Catalogue:
    return Catalogue(store, root, now=lambda: T0)


@pytest.mark.xfail(strict=True, reason="risk: a lookup without a binding reads whole chat files; see sdd/TODO.md")
@pytest.mark.parametrize("known", [False, True], ids=["unknown-id", "untagged-chat"])
def test_lookup_without_a_binding_reads_no_whole_file(root: Path, known: bool) -> None:
    """Look up an ID that no tag names: an unknown ID, or the ID of an untagged chat (C3)."""
    store = FakeChatStore()
    chat = store.add(root)
    store.add(root)
    session_id = chat if known else str(uuid.uuid4())

    async def scenario() -> None:
        record = await make(store, root).get(session_id)
        assert (record.claude_session_id if record is not None else None) == (chat if known else None)
        assert store.file_reads == []

    run(scenario)


@pytest.mark.xfail(strict=True, reason="risk: an old chat with a failed tag clear brings a deleted session back; "
                                       "see sdd/TODO.md")
def test_deleted_session_stays_deleted_after_a_failed_clear(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        first_run = make(store, root)
        record = await first_run.create("c", ".", False)
        old, new = store.add(root), store.add(root)
        await first_run.bind(record.id, old)
        store.clear_error = ChatStoreError("busy")
        await first_run.bind(record.id, new)                # the clear of the tag of the old chat fails
        store.clear_error = None
        store.push_out_tag(old)                             # the tag leaves the 64 KB tail of the old chat
        assert await make(store, root).delete(record.id)    # after a restart
        assert await make(store, root).get(record.id) is None   # after another restart

    run(scenario)


@pytest.mark.xfail(strict=True, reason="risk: a session without model in its tag follows the default of the "
                                       "configuration at each process start; see sdd/TODO.md")
def test_new_session_keeps_the_default_model_of_its_creation(root: Path) -> None:
    async def scenario() -> None:
        rig = Rig(root)
        sid = await rig.create()
        await rig.command(sid, "first")
        tag = decode_tag(rig.store.chats[rig.clients[0].session_id].tag)
        assert tag is not None and (tag.model, tag.effort) == ("opus", "medium")      # decision R2a
        await rig.timer.advance(61)                          # the grace ends the process
        assert rig.sessions.open_sessions() == 0
        rig.config["claude.model"], rig.config["claude.effort"] = "sonnet", "high"
        await rig.command(sid, "second")
        await settle()
        assert len(rig.clients) == 2
        assert (rig.clients[1].options.model, rig.clients[1].options.effort) == ("opus", "medium")
        await rig.sessions.shutdown()

    run(scenario)


# ---------------------------------------------------------------------------
# Target test: the real Claude Code
# ---------------------------------------------------------------------------

def settings_files(home: Path) -> dict[str, str]:
    """The settings files of Claude Code in a test HOME: path relative to the home -> content."""
    found: dict[str, str] = {}
    config = home / ".claude"
    for path in [home / ".claude.json", config / ".claude.json", *sorted(config.glob("settings*.json"))]:
        if path.is_file():
            found[str(path.relative_to(home))] = path.read_text(encoding="utf-8")
    return found


def models_in(files: dict[str, str]) -> dict[str, str]:
    """The value of the key ``model`` (at the top level) in each settings file that has it."""
    models: dict[str, str] = {}
    for name, text in files.items():
        try:
            body: object = json.loads(text)
        except ValueError:
            continue
        if isinstance(body, dict) and "model" in body:
            models[name] = str(body["model"])
    return models


async def model_command(home: Path, work: Path) -> str:
    """Send ``/model haiku`` to the real Claude Code. Give the text of the result.

    The OAuth token is only in the environment of the test process. Thus no argument and no
    option holds it, and a traceback cannot show it. The error of the SDK is replaced with its text only.
    """
    options = ClaudeAgentOptions(
        cwd=str(work), model="sonnet", permission_mode="default",
        env={"HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / ".claude")})
    reply = ""
    try:
        client = ClaudeSDKClient(options)
        await client.connect()
        try:
            await client.query("/model haiku")
            async for message in client.receive_messages():
                if isinstance(message, ResultMessage):
                    reply = message.result or ""
                    break
        finally:
            await client.disconnect()
    except Exception as exc:  # noqa: BLE001 - the chained traceback can show the environment
        raise RuntimeError(f"Claude Code failed: {type(exc).__name__}: {exc}") from None
    return reply


def put_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """Put the token of the vault into the environment of the test. Remove the other credentials."""
    secrets = vault.VaultSecrets(vault.find(VAULT, COMPONENT), {"token": {"entry": SYSTEM, "key": "token"}},
                                 vault.vault_tool(COMPONENT))
    for name in OTHER_CREDENTIALS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(TOKEN_ENV, secrets.open().get("token"))


@pytest.mark.target
@pytest.mark.target_claude
def test_model_command_leaves_the_user_settings_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Start the real Claude Code with a new test HOME. Send ``/model haiku``. The settings keep their model.

    The HOME is in tmp_path, in .local_assets/ of the component. pytest deletes it at a later run.
    """
    home, work = tmp_path / "home", tmp_path / "work"
    for folder in (home / ".claude", work):
        folder.mkdir(parents=True)
    put_token(monkeypatch)
    before = settings_files(home)
    reply = asyncio.run(asyncio.wait_for(model_command(home, work), timeout=180))
    after = settings_files(home)
    assert reply.startswith("Set model to"), f"Claude Code did not do /model: {reply!r}"
    assert "haiku" not in models_in(after).values()
    assert models_in(after) == models_in(before)
