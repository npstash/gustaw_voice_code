"""Secrets for the two parts. The only real source is the vault (shared/tools/auth).

The configuration of each part has this section (DESIGN.md, section 8.6)::

    credentials:
      vault_home: ../../../../vaults/vault-voice_code
      vault_tool: ../../../../shared/tools/auth
      secrets:
        <name>: {entry: "<vault entry>", key: "<secret key>"}

A part opens its secrets at start. Tests use FakeSecrets.
"""
from __future__ import annotations

import importlib
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol


class SecretError(RuntimeError):
    """A secret is not available."""


class Secrets(Protocol):
    def get(self, name: str) -> str: ...


class FakeSecrets:
    """Secrets in memory, for tests."""

    def __init__(self, values: Mapping[str, str]):
        self._values = dict(values)

    def get(self, name: str) -> str:
        try:
            return self._values[name]
        except KeyError:
            raise SecretError(f"no secret '{name}'") from None


def repo_root(start: Path | None = None) -> Path:
    """Find the root of the workspace: the folder that holds shared/tools/auth."""
    here = (start or Path(__file__)).resolve()
    for folder in [here, *here.parents]:
        if (folder / "shared" / "tools" / "auth" / "src" / "credstore.py").is_file():
            return folder
    raise SecretError(
        "the vault tool shared/tools/auth was not found; clone the repository shared "
        "in the layout of INSTRUCTIONS.md, section 3, or set credentials.vault_tool")


def load_credstore(tool_dir: Path | None = None):
    """Import the credstore module of the vault tool in ``tool_dir`` (default: found in the workspace)."""
    tool = Path(tool_dir) if tool_dir is not None else repo_root() / "shared" / "tools" / "auth"
    src = tool / "src"
    if not (src / "credstore.py").is_file():
        raise SecretError(f"the vault tool was not found in {tool}; set credentials.vault_tool")
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    return importlib.import_module("credstore")


def resolve_path(base_dir: Path, value: str) -> Path:
    """Resolve a path from a configuration file. A relative path starts at the project folder."""
    path = Path(value)
    if not path.is_absolute():
        path = (Path(base_dir) / path).resolve()
    return path


class VaultSecrets:
    """Secrets from the vault. ``open()`` reads all of them at once."""

    def __init__(self, vault_home: Path, refs: Mapping[str, Mapping[str, str]], tool_dir: Path | None = None):
        self.vault_home = Path(vault_home)
        self.tool_dir = tool_dir
        self.refs = {name: dict(ref) for name, ref in refs.items()}
        self._values: dict[str, str] = {}

    def open(self, names: list[str] | None = None) -> "VaultSecrets":
        credstore = load_credstore(self.tool_dir)
        cache: dict[str, object] = {}
        for name in names if names is not None else list(self.refs):
            ref = self.refs.get(name)
            if ref is None:
                raise SecretError(f"the configuration names no vault entry for '{name}'")
            entry, key = ref["entry"], ref["key"]
            try:
                if entry not in cache:
                    cache[entry] = credstore.get_credential(entry, vault_home=self.vault_home)
                value = cache[entry].secrets().get(key)
            except credstore.CredentialError as exc:
                raise SecretError(f"vault entry '{entry}': {exc}") from None
            if not value:
                raise SecretError(f"vault entry '{entry}' has no value for '{key}'")
            self._values[name] = value
        return self

    def get(self, name: str) -> str:
        try:
            return self._values[name]
        except KeyError:
            raise SecretError(f"the secret '{name}' is not open") from None


def from_config(base_dir: Path, credentials: Mapping) -> VaultSecrets:
    """Make a VaultSecrets from the ``credentials`` section. ``base_dir`` is the folder of the part."""
    home = resolve_path(base_dir, credentials["vault_home"])
    tool = resolve_path(base_dir, credentials["vault_tool"]) if credentials.get("vault_tool") else None
    return VaultSecrets(home, credentials.get("secrets", {}), tool)
