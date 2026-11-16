"""The workspace root and the workspace folders of the sessions (SRS.md, REQ-149; DESIGN.md, section 6.1).

A workspace is the root itself or one folder directly below the root.
"""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from voice_code_common.dependencies import DependencyError, repo_root

ROOT_NAME = "."     # the relative form of the root itself


class WorkspaceError(ValueError):
    """The base class of the workspace errors."""


class WorkspaceRootError(WorkspaceError):
    """WORKSPACE_ROOT is not usable. The text gives the reason."""


class InvalidWorkspaceError(WorkspaceError):
    """The workspace path is not valid: nested, a symlink or outside the root. The API answers 400."""


class WorkspaceNotFoundError(WorkspaceError):
    """The workspace folder does not exist and the request has no force. The API answers 404."""


def _git_root(path: Path) -> Path | None:
    for folder in [path, *path.parents]:
        if (folder / ".git").exists():
            return folder
    return None


def system_root(start: Path) -> Path | None:
    """Give the folder of the system that holds ``start``, or None.

    It is the first folder upwards with ``.git`` or ``dependencies.txt``. The image has no
    ``.git``. There, ``dependencies.txt`` marks the folder of the system.
    """
    try:
        return repo_root(start)
    except DependencyError:
        return None


OWN_CLONE = system_root(Path(__file__).resolve().parent)    # the clone of the system; tests change it


def _is_submodule(root: Path) -> bool:
    """A submodule has a .git file that points into the modules folder of its parent.

    The .git file of a worktree can also have a folder ``modules`` in its path. Thus a folder
    ``modules`` before the folder ``.git`` does not count.
    """
    marker = root / ".git"
    if not marker.is_file():
        return False
    try:
        text = marker.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        if not line.startswith("gitdir:"):
            continue
        parts = PurePosixPath(line[len("gitdir:"):].strip().replace("\\", "/")).parts
        if ".git" in parts:
            last = len(parts) - 1 - parts[::-1].index(".git")
            parts = parts[last + 1:]
        return "modules" in parts[:-1]
    return False


def check_root(path: str | Path) -> Path:
    """Give the resolved WORKSPACE_ROOT. Raise WorkspaceRootError if it is not usable.

    The root must be an existing folder. It must not be in the clone of the system.
    It must not be in a submodule.
    """
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise WorkspaceRootError(f"server.workspace_root is not a folder: {root}")
    own = OWN_CLONE
    if own is not None and (root == own or own in root.parents):
        raise WorkspaceRootError(f"server.workspace_root must not be in the clone of the system: {root}")
    repo = _git_root(root)
    if repo is not None and _is_submodule(repo):
        raise WorkspaceRootError(f"server.workspace_root must not be a submodule: {root}")
    return root


def _name(workspace: str) -> str:
    """Give the folder name of a workspace path, or ROOT_NAME. Raise InvalidWorkspaceError."""
    text = workspace.strip()
    if not text:
        raise InvalidWorkspaceError("the workspace is empty")
    if "\\" in text or any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise InvalidWorkspaceError(f"the workspace has a forbidden character: {workspace!r}")
    parts = PurePosixPath(text.lstrip("/")).parts
    if not parts:
        return ROOT_NAME
    if len(parts) > 1:
        raise InvalidWorkspaceError(f"the workspace must be one folder below the root: {workspace!r}")
    if parts[0] == "..":
        raise InvalidWorkspaceError(f"the workspace is outside the root: {workspace!r}")
    return parts[0]


def resolve(root: Path, workspace: str, force: bool) -> tuple[str, Path]:
    """Give the relative form and the path of a workspace (decision C7).

    ``root`` is the result of check_root. ``x``, ``/x`` and ``./x`` give ``root/x``.
    ``/`` and ``.`` give the root. An empty text is not valid. With ``force``, make the one
    missing folder.
    Raise InvalidWorkspaceError (400) or WorkspaceNotFoundError (404).
    """
    name = _name(workspace)
    if name == ROOT_NAME:
        if not root.is_dir():
            raise WorkspaceNotFoundError(f"the workspace root does not exist: {root}")
        return ROOT_NAME, root
    path = root / name
    if path.is_symlink():
        raise InvalidWorkspaceError(f"the workspace is a symlink: {workspace!r}")
    if not path.exists():
        if not force:
            raise WorkspaceNotFoundError(f"the workspace folder does not exist: {path}")
        try:
            path.mkdir(exist_ok=True)
        except OSError as exc:
            raise WorkspaceNotFoundError(f"the workspace folder cannot be made: {path}: {exc}") from None
    if path.is_symlink() or path.resolve().parent != root.resolve():
        raise InvalidWorkspaceError(f"the workspace resolves outside the root: {workspace!r}")
    if not path.is_dir():
        raise InvalidWorkspaceError(f"the workspace is not a folder: {workspace!r}")
    return name, path


def relative(root: Path, cwd: str) -> str | None:
    """Give the relative form of the working folder of a chat.

    Give None if the folder is outside the root or more than one level below it (decision C6).
    """
    if not cwd:
        return None
    path = Path(os.path.normpath(cwd))
    if path == root:
        return ROOT_NAME
    if path.parent == root and path.name not in ("", ".", ".."):
        return path.name
    return None
