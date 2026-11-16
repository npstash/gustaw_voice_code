"""Tests of the workspaces and the session catalogue (decisions C1 to C7, SRS.md REQ-149, REQ-150, REQ-154, REQ-155)."""
from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from claude_code_server import workspace as workspace_module
from claude_code_server.catalogue import (
    Catalogue,
    ChatInfo,
    ChatNotFoundError,
    ChatStore,
    ChatStoreError,
    SdkChatStore,
    SessionCatalogue,
    SessionNotFoundError,
    SessionState,
    Tag,
    decode_tag,
    encode_tag,
    projects_folder,
)
from claude_code_server.workspace import (
    InvalidWorkspaceError,
    WorkspaceNotFoundError,
    WorkspaceRootError,
    check_root,
    relative,
    resolve,
    system_root,
)
from voice_code_common import messages

T0 = datetime(2026, 11, 16, 10, 0, 0, tzinfo=UTC)


def run[R](make: Callable[[], Coroutine[object, object, R]]) -> R:
    return asyncio.run(make())


@pytest.fixture(autouse=True)
def own_clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The clone of the system is a folder of the test, so that tmp_path is not in it.

    tmp_path is in this clone, which can be a submodule. The folder .git in tmp_path ends the
    search of the repository of a root at tmp_path.
    """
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


# ---------------------------------------------------------------------------
# A fake session store of Claude Code
# ---------------------------------------------------------------------------

class FakeChatStore:
    """A ChatStore in memory. The same contract as SdkChatStore."""

    def __init__(self) -> None:
        self.chats: dict[str, ChatInfo] = {}
        self.tags_written: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.tag_error: ChatStoreError | None = None
        self.delete_error: ChatStoreError | None = None

    def add(self, cwd: Path | str, *, tag: str | None = None, title: str | None = "a chat",
            modified: datetime = T0, created: datetime | None = T0, chat_id: str | None = None) -> str:
        chat_id = chat_id or str(uuid.uuid4())
        self.chats[chat_id] = ChatInfo(session_id=chat_id, cwd=str(cwd), tag=tag, title=title,
                                       created_at=created, last_modified=modified)
        return chat_id

    async def list_chats(self) -> list[ChatInfo]:
        return list(self.chats.values())

    async def get_chat(self, session_id: str) -> ChatInfo | None:
        return self.chats.get(session_id)

    async def tag_chat(self, session_id: str, tag: str) -> None:
        if self.tag_error is not None:
            raise self.tag_error
        chat = self.chats.get(session_id)
        if chat is None:
            raise ChatNotFoundError(session_id)
        self.chats[session_id] = replace(chat, tag=tag)
        self.tags_written.append((session_id, tag))

    async def delete_chat(self, session_id: str) -> None:
        if self.delete_error is not None:
            raise self.delete_error
        if self.chats.pop(session_id, None) is not None:
            self.deleted.append(session_id)


def tag_of(store: FakeChatStore, chat_id: str) -> Tag | None:
    return decode_tag(store.chats[chat_id].tag)


def make(store: ChatStore, root: Path | str, **states: SessionState) -> Catalogue:
    return Catalogue(store, root, state=lambda session_id: states.get(session_id, "idle"), now=lambda: T0)


# ---------------------------------------------------------------------------
# Workspace root (REQ-149, decision B4)
# ---------------------------------------------------------------------------

def test_root_must_exist(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceRootError, match="not a folder"):
        check_root(tmp_path / "missing")
    file = tmp_path / "file"
    file.write_text("x")
    with pytest.raises(WorkspaceRootError, match="not a folder"):
        check_root(file)


def test_root_must_not_be_in_the_clone(own_clone: Path) -> None:
    inside = own_clone / "work"
    inside.mkdir()
    for path in (own_clone, inside):
        with pytest.raises(WorkspaceRootError, match="clone of the system"):
            check_root(path)


def test_root_must_not_be_a_submodule(tmp_path: Path) -> None:
    sub = tmp_path / "parent" / "sub"
    (sub / "inner").mkdir(parents=True)
    (sub / ".git").write_text("gitdir: ../.git/modules/sub\n")
    for path in (sub, sub / "inner"):
        with pytest.raises(WorkspaceRootError, match="submodule"):
            check_root(path)


@pytest.mark.parametrize("gitdir", [
    "../.git/modules/sub", "/x/.git/modules/a/b", "/x/.git/worktrees/w/modules/sub", "/x/gitdirs/super/modules/sub",
    "C:\\x\\.git\\modules\\sub",
])
def test_submodule_forms(tmp_path: Path, gitdir: str) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / ".git").write_text(f"gitdir: {gitdir}\n")
    with pytest.raises(WorkspaceRootError, match="submodule"):
        check_root(sub)


def test_root_in_a_repository_or_worktree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    assert check_root(repo) == repo.resolve()
    for number, gitdir in enumerate(("/x/.git/worktrees/w", "/home/modules/x/.git/worktrees/w", "/x/modules")):
        worktree = tmp_path / f"worktree{number}"
        worktree.mkdir()
        (worktree / ".git").write_text(f"gitdir: {gitdir}\n")
        assert check_root(str(worktree)) == worktree.resolve()


def test_system_root_without_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The image has no .git. The file dependencies.txt marks the folder of the system."""
    system = tmp_path / "image" / "projects" / "voice_code"
    source = system / "components" / "claude_code_server" / "src"
    source.mkdir(parents=True)
    (system / "dependencies.txt").write_text("")
    assert system_root(source) == system
    monkeypatch.setattr(workspace_module, "OWN_CLONE", system_root(source))
    with pytest.raises(WorkspaceRootError, match="clone of the system"):
        check_root(source)
    outside = tmp_path / "image" / "projects-other"
    outside.mkdir()
    assert check_root(outside) == outside.resolve()


def test_own_clone_is_the_clone_of_this_file() -> None:
    clone = system_root(Path(workspace_module.__file__).resolve().parent)
    assert clone is not None and (clone / "components" / "claude_code_server").is_dir()


# ---------------------------------------------------------------------------
# Workspace paths (decision C7)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["/", ".", "./", "//", " . ", "/."])
def test_root_forms(root: Path, text: str) -> None:
    assert resolve(root, text, False) == (".", root)


@pytest.mark.parametrize("text", ["x", "/x", "./x", " x ", "x/"])
def test_one_level_forms(root: Path, text: str) -> None:
    (root / "x").mkdir()
    assert resolve(root, text, False) == ("x", root / "x")


@pytest.mark.parametrize("text", ["a/b", "/a/b", "./a/b", "..", "../x", "/..", "./..", "a/..", "a\\b", "", "  ",
                                  "a\nb", "a\0b"])
def test_invalid_paths(root: Path, text: str) -> None:
    (root / "a" / "b").mkdir(parents=True)
    with pytest.raises(InvalidWorkspaceError):
        resolve(root, text, True)


def test_symlinks_are_refused(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    (root / "inner").mkdir()
    (root / "alias").symlink_to(root / "inner", target_is_directory=True)
    (root / "dangling").symlink_to(tmp_path / "nothing")
    for name in ("link", "alias", "dangling"):
        with pytest.raises(InvalidWorkspaceError, match="symlink"):
            resolve(root, name, True)
    assert not (tmp_path / "nothing").exists()


def test_a_file_is_no_workspace(root: Path) -> None:
    (root / "file").write_text("x")
    with pytest.raises(InvalidWorkspaceError, match="not a folder"):
        resolve(root, "file", False)


def test_missing_folder_and_force(root: Path) -> None:
    with pytest.raises(WorkspaceNotFoundError):
        resolve(root, "new", False)
    assert not (root / "new").exists()
    assert resolve(root, "/new", True) == ("new", root / "new")
    assert (root / "new").is_dir()


def test_relative_forms(root: Path, tmp_path: Path) -> None:
    assert relative(root, str(root)) == "."
    assert relative(root, str(root) + "/") == "."
    assert relative(root, str(root / "x")) == "x"
    assert relative(root, str(root / "x" / "y")) is None
    assert relative(root, str(tmp_path)) is None
    assert relative(root, str(root / "x" / "..")) == "."
    assert relative(root, "") is None
    assert relative(root, "x") is None


# ---------------------------------------------------------------------------
# Tag format (decision C1)
# ---------------------------------------------------------------------------

def test_tag_round_trip() -> None:
    tag = Tag(client="voice_code", session="s-1", created_at=T0)
    text = encode_tag(tag)
    assert json.loads(text) == {"client": "voice_code", "session": "s-1", "created_at": "2026-11-16T10:00:00.000Z"}
    assert decode_tag(text) == tag
    assert decode_tag(encode_tag(replace(tag, client=None))) == replace(tag, client=None)
    assert decode_tag('{"client":null,"session":"s","created_at":"2026-11-16T10:00:00+00:00"}') == Tag(None, "s", T0)


@pytest.mark.parametrize("text", [
    None, "", "experiment", "[1]", "{",
    '{"client":"c","session":"s"}',
    '{"client":"c","session":"s","created_at":"2026-11-16T10:00:00Z","x":1}',
    '{"client":1,"session":"s","created_at":"2026-11-16T10:00:00Z"}',
    '{"client":"c","session":"","created_at":"2026-11-16T10:00:00Z"}',
    '{"client":"c","session":5,"created_at":"2026-11-16T10:00:00Z"}',
    '{"client":"c","session":"s","created_at":"2026-11-16T10:00:00"}',
    '{"client":"c","session":"s","created_at":"2026-11-16T10:00:00+01:00"}',
    '{"client":"c","session":"s","created_at":"yesterday"}',
])
def test_invalid_tags(text: str | None) -> None:
    assert decode_tag(text) is None


# ---------------------------------------------------------------------------
# Catalogue over the fake store
# ---------------------------------------------------------------------------

def test_new_session_lives_in_memory(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        catalogue: SessionCatalogue = make(store, root)
        record = await catalogue.create("voice_code", "/project", True)
        assert uuid.UUID(record.id)
        assert (record.workspace, record.workspace_path) == ("project", root / "project")
        assert (record.claude_session_id, record.title, record.client) == (None, None, "voice_code")
        assert record.created_at == record.last_modified == T0
        assert [r.id for r in await catalogue.list()] == [record.id]
        assert await catalogue.get(record.id) == record
        body = messages.validate("Session", catalogue.body(record))
        assert body["workspace_path"] == str(root / "project")
        assert body["created_at"] == "2026-11-16T10:00:00.000Z"
        assert body["agent"] == "claude" and body["state"] == "idle"
        messages.validate("SessionList", catalogue.list_body(await catalogue.list()))
        # A restart before the first command loses the session (C2).
        assert await make(store, root).get(record.id) is None

    run(scenario)
    assert store.tags_written == []


def test_create_errors(root: Path) -> None:
    async def scenario() -> None:
        catalogue = make(FakeChatStore(), root)
        with pytest.raises(WorkspaceNotFoundError):
            await catalogue.create("c", "missing", False)
        with pytest.raises(InvalidWorkspaceError):
            await catalogue.create("c", "a/b", True)
        assert await catalogue.list() == []

    run(scenario)


def test_unusable_root(tmp_path: Path, own_clone: Path) -> None:
    store = FakeChatStore()
    store.add(own_clone)

    async def scenario() -> None:
        for root in (tmp_path / "missing", own_clone):
            catalogue = make(store, root)
            assert catalogue.root_error is not None
            with pytest.raises(WorkspaceNotFoundError, match=re.escape(catalogue.root_error)):
                await catalogue.create("c", ".", True)
            assert await catalogue.list() == []

    run(scenario)


def test_bind_writes_the_tag_when_the_chat_file_exists(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        catalogue = make(store, root)
        record = await catalogue.create("voice_code", ".", False)
        claude_id = str(uuid.uuid4())
        await catalogue.bind(record.id, claude_id)          # Claude Code has no file yet
        assert store.tags_written == []
        current = await catalogue.get(record.id)
        assert current is not None and current.claude_session_id == claude_id and current.title is None
        store.add(root, chat_id=claude_id, title="Fix the build", modified=T0 + timedelta(minutes=5))
        assert [r.id for r in await catalogue.list()] == [record.id]   # no second session for the chat
        await catalogue.bind(record.id, claude_id)
        assert tag_of(store, claude_id) == Tag("voice_code", record.id, T0)
        await catalogue.bind(record.id, claude_id)          # idempotent
        assert len(store.tags_written) == 1
        current = await catalogue.get(record.id)
        assert current is not None and current.title == "Fix the build"
        assert current.last_modified == T0 + timedelta(minutes=5)

        # After a restart, the tag gives the same session (REQ-154).
        later = make(store, root)
        found = await later.list()
        assert [(r.id, r.client, r.workspace, r.claude_session_id, r.created_at) for r in found] == [
            (record.id, "voice_code", ".", claude_id, T0)]
        assert await later.get(record.id) == found[0]

    run(scenario)


def test_bind_writes_the_tag_again_when_it_is_lost(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        catalogue = make(store, root)
        record = await catalogue.create("c", ".", False)
        claude_id = store.add(root)
        await catalogue.bind(record.id, claude_id)
        store.chats[claude_id] = replace(store.chats[claude_id], tag=None)   # out of the tail of the file
        await catalogue.bind(record.id, claude_id)
        assert len(store.tags_written) == 2
        assert tag_of(store, claude_id) == Tag("c", record.id, T0)

    run(scenario)


def test_failed_tag_write_is_retried(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        catalogue = make(store, root)
        record = await catalogue.create("c", ".", False)
        claude_id = store.add(root)
        store.tag_error = ChatStoreError("disk full")
        await catalogue.bind(record.id, claude_id)
        assert tag_of(store, claude_id) is None
        assert [r.id for r in await catalogue.list()] == [record.id]
        store.tag_error = None
        await catalogue.bind(record.id, claude_id)
        assert tag_of(store, claude_id) == Tag("c", record.id, T0)

    run(scenario)


def test_untagged_chats(root: Path, tmp_path: Path) -> None:
    store = FakeChatStore()
    plain = store.add(root / "x", created=T0 - timedelta(days=1))
    foreign = store.add(root, tag="experiment", created=None, modified=T0 - timedelta(hours=1))
    store.add(tmp_path / "elsewhere")                     # C6: outside the root
    deep = store.add(root / "x" / "y")                     # C6: nested
    store.add(root / "z", tag=encode_tag(Tag("other", "api-z", T0)))

    async def scenario() -> None:
        catalogue = make(store, root)
        found = {r.id: r for r in await catalogue.list()}
        assert set(found) == {plain, foreign, "api-z"}
        assert (found[plain].client, found[plain].workspace, found[plain].claude_session_id) == (None, "x", plain)
        assert found[plain].created_at == T0 - timedelta(days=1)
        assert found[foreign].created_at == T0 - timedelta(hours=1)    # no time in the chat: last change
        assert found["api-z"].client == "other"
        assert await catalogue.get(deep) is None
        for record in found.values():
            messages.validate("Session", catalogue.body(record))

        # C3: the first bind writes the tag with this ID and the client null.
        await catalogue.bind(plain, plain)
        assert tag_of(store, plain) == Tag(None, plain, T0 - timedelta(days=1))
        await catalogue.bind(foreign, foreign)
        assert tag_of(store, foreign) == Tag(None, foreign, T0 - timedelta(hours=1))
        assert {r.id for r in await make(store, root).list()} == {plain, foreign, "api-z"}
        with pytest.raises(SessionNotFoundError):
            await catalogue.bind(deep, deep)

    run(scenario)


def test_new_chat_after_clear_deletes_the_old_chat(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        catalogue = make(store, root)
        record = await catalogue.create("c", ".", False)
        first = store.add(root)
        await catalogue.bind(record.id, first)
        second = str(uuid.uuid4())
        await catalogue.bind(record.id, second)              # /clear; no file of the new chat yet
        assert first in store.chats                           # the old chat stays until the new tag
        assert [r.claude_session_id for r in await catalogue.list()] == [second]
        store.add(root, chat_id=second)
        await catalogue.bind(record.id, second)
        assert store.deleted == [first]
        assert tag_of(store, second) == Tag("c", record.id, T0)
        found = await make(store, root).list()
        assert [(r.id, r.claude_session_id) for r in found] == [(record.id, second)]

    run(scenario)


def test_failed_delete_of_the_old_chat_is_retried(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        catalogue = make(store, root)
        record = await catalogue.create("c", ".", False)
        first, second = store.add(root), store.add(root)
        await catalogue.bind(record.id, first)
        store.delete_error = ChatStoreError("busy")
        await catalogue.bind(record.id, second)
        assert first in store.chats
        assert [r.claude_session_id for r in await catalogue.list()] == [second]
        store.delete_error = None
        await catalogue.bind(record.id, second)
        assert store.deleted == [first]

    run(scenario)


def test_duplicate_tags_give_the_newest_chat(root: Path) -> None:
    store = FakeChatStore()
    tag = encode_tag(Tag("c", "api-1", T0))
    store.add(root, tag=tag, modified=T0)
    newer = store.add(root, tag=tag, modified=T0 + timedelta(hours=1))

    async def scenario() -> None:
        catalogue = make(store, root)
        found = await catalogue.list()
        assert [(r.id, r.claude_session_id) for r in found] == [("api-1", newer)]
        found_again = await make(store, root).get("api-1")
        assert found_again is not None and found_again.claude_session_id == newer

    run(scenario)


def test_get_gives_the_newest_chat_of_a_session_with_its_own_chat_id(root: Path) -> None:
    """A chat with no tag got a command (C3), then /clear. The old chat was not deleted."""
    store = FakeChatStore()
    old = store.add(root)
    store.chats[old] = replace(store.chats[old], tag=encode_tag(Tag(None, old, T0)))
    newer = store.add(root, tag=encode_tag(Tag(None, old, T0)), modified=T0 + timedelta(hours=1))

    async def scenario() -> None:
        found = await make(store, root).get(old)             # no list before it: no hint
        assert found is not None and found.claude_session_id == newer
        catalogue = make(store, root)
        assert [(r.id, r.claude_session_id) for r in await catalogue.list()] == [(old, newer)]
        found = await catalogue.get(old)
        assert found is not None and found.claude_session_id == newer

    run(scenario)


def test_delete(root: Path, tmp_path: Path) -> None:
    store = FakeChatStore()
    tag = encode_tag(Tag("c", "api-1", T0))
    old = store.add(root, tag=tag)
    current = store.add(root, tag=tag, modified=T0 + timedelta(hours=1))
    plain = store.add(root)
    outside = store.add(tmp_path)

    async def scenario() -> None:
        catalogue = make(store, root)
        assert await catalogue.delete("api-1")
        assert old not in store.chats and current not in store.chats
        assert await catalogue.get("api-1") is None
        assert await catalogue.delete(plain)
        assert plain not in store.chats
        assert not await catalogue.delete(outside)          # C6
        assert outside in store.chats
        assert not await catalogue.delete("unknown")

        record = await catalogue.create("c", ".", False)
        assert await catalogue.delete(record.id)            # only in memory
        assert await catalogue.get(record.id) is None
        record = await catalogue.create("c", ".", False)
        chat = store.add(root)
        await catalogue.bind(record.id, chat)
        assert await catalogue.delete(record.id)
        assert chat not in store.chats and await catalogue.get(record.id) is None

    run(scenario)


def test_delete_failure_keeps_the_session(root: Path) -> None:
    store = FakeChatStore()

    async def scenario() -> None:
        catalogue = make(store, root)
        record = await catalogue.create("c", ".", False)
        chat = store.add(root)
        await catalogue.bind(record.id, chat)
        store.delete_error = ChatStoreError("busy")
        with pytest.raises(ChatStoreError):
            await catalogue.delete(record.id)
        assert await catalogue.get(record.id) is not None

    run(scenario)


def test_state_source(root: Path) -> None:
    async def scenario() -> None:
        catalogue = make(FakeChatStore(), root)
        record = await catalogue.create("c", ".", False)
        states: dict[str, SessionState] = {record.id: "working"}
        catalogue.set_state_source(lambda session_id: states.get(session_id, "idle"))
        assert messages.validate("Session", catalogue.body(record))["state"] == "working"
        states[record.id] = "stopped"
        body = messages.validate("SessionList", catalogue.list_body([record]))
        assert body == {"sessions": [catalogue.body(record)]}

    run(scenario)


# ---------------------------------------------------------------------------
# The store of the Claude Agent SDK, on real files in a temporary home
# ---------------------------------------------------------------------------

def write_chat(home: Path, cwd: Path, chat_id: str, prompt: str, when: datetime) -> Path:
    """Write a chat file in the format that Claude Code writes and the SDK reads."""
    folder = projects_folder(home) / re.sub(r"[^a-zA-Z0-9]", "-", str(cwd))
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{chat_id}.jsonl"
    lines = [
        {"type": "user", "uuid": str(uuid.uuid4()), "parentUuid": None, "sessionId": chat_id,
         "cwd": str(cwd), "timestamp": when.isoformat().replace("+00:00", "Z"),
         "message": {"role": "user", "content": prompt}},
        {"type": "assistant", "uuid": str(uuid.uuid4()), "sessionId": chat_id, "cwd": str(cwd),
         "timestamp": when.isoformat().replace("+00:00", "Z"),
         "message": {"role": "assistant", "content": [{"type": "text", "text": "OK"}]}},
    ]
    file.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return file


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    return folder


def test_sdk_store_needs_the_same_home(home: Path, tmp_path: Path) -> None:
    SdkChatStore(home)
    with pytest.raises(ChatStoreError, match="set HOME"):
        SdkChatStore(tmp_path / "other")


def test_sdk_store_on_real_files(home: Path, root: Path) -> None:
    (root / "x").mkdir()
    plain = str(uuid.uuid4())
    file = write_chat(home, root / "x", plain, "Fix the build", T0)
    other = str(uuid.uuid4())
    write_chat(home, root.parent, other, "Outside", T0)

    async def scenario() -> None:
        store = SdkChatStore(home)
        chats = {chat.session_id: chat for chat in await store.list_chats()}
        assert set(chats) == {plain, other}
        assert chats[plain].cwd == str(root / "x")
        assert chats[plain].title == "Fix the build"
        assert chats[plain].created_at == T0
        with pytest.raises(ChatNotFoundError):
            await store.tag_chat(str(uuid.uuid4()), "x")
        await store.delete_chat(str(uuid.uuid4()))          # no error for a missing chat
        assert await store.get_chat("not-a-uuid") is None

        catalogue = make(store, root)
        found = await catalogue.list()
        assert [(r.id, r.client, r.workspace) for r in found] == [(plain, None, "x")]   # C3, C6
        messages.validate("Session", catalogue.body(found[0]))

        record = await catalogue.create("voice_code", "x", False)
        await catalogue.bind(record.id, plain)              # the API session takes over the chat
        info = await store.get_chat(plain)
        assert info is not None and decode_tag(info.tag) == Tag("voice_code", record.id, T0)
        assert await make(store, root).get(record.id) is not None
        assert await make(store, root).get(plain) is None

        assert await make(store, root).delete(record.id)
        assert not file.exists()

    run(scenario)


def test_sdk_store_tag_with_a_different_offset_is_no_tag(home: Path, root: Path) -> None:
    chat = str(uuid.uuid4())
    write_chat(home, root, chat, "Hello", T0)

    async def scenario() -> None:
        store = SdkChatStore(home)
        tag = encode_tag(Tag("c", "api", T0)).replace("Z", "+02:00")
        await store.tag_chat(chat, tag)
        found = await make(store, root).list()
        assert [r.id for r in found] == [chat]
        assert found[0].created_at == T0

    run(scenario)


def test_sdk_store_tag_out_of_the_tail_is_written_again(home: Path, root: Path) -> None:
    """The SDK reads the tag only from the last 64 KB of the chat file. The next bind repairs it."""
    chat = str(uuid.uuid4())
    file = write_chat(home, root, chat, "Hello", T0)

    async def scenario() -> None:
        store = SdkChatStore(home)
        catalogue = make(store, root)
        record = await catalogue.create("c", ".", False)
        await catalogue.bind(record.id, chat)
        assert [r.id for r in await make(store, root).list()] == [record.id]
        line = {"type": "assistant", "uuid": str(uuid.uuid4()), "sessionId": chat, "cwd": str(root),
                "message": {"role": "assistant", "content": [{"type": "text", "text": "x" * 70000}]}}
        with file.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(line) + "\n")
        info = await store.get_chat(chat)
        assert info is not None and info.tag is None
        assert [r.id for r in await make(store, root).list()] == [chat]    # a restart now gives the Claude ID
        await catalogue.bind(record.id, chat)
        info = await store.get_chat(chat)
        assert info is not None and decode_tag(info.tag) == Tag("c", record.id, T0)
        assert file.read_text(encoding="utf-8").count('{"type":"tag"') == 2

    run(scenario)
