"""The secrets of the process, through ``secrets_proxy``: from vaultkeeper, from the vault or from the environment.

The configuration has this section::

    credentials:
      vault: ""           # VAULT; empty: each secret comes from its environment variable
      vaultkeeper: ""     # VAULTKEEPER, the socket of the daemon vaultkeeper; with VAULT: the secrets come from it
      secrets:
        <name>: {entry: "<vault entry>", key: "<secret key>", env: "<VARIABLE>"}

The local file of the host names the vault and the vault entries. The project names none. The
process opens its secrets at the start. Tests use FakeSecrets.
"""
from __future__ import annotations

from collections.abc import Mapping, MutableMapping, Sequence
from pathlib import Path
from typing import Protocol

from . import dependencies, secrets_proxy
from .jsontypes import JsonObject

SecretError = secrets_proxy.SecretError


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


class ProxySecrets:
    """The secrets that ``secrets_proxy`` read at the start."""

    def __init__(self, secrets: secrets_proxy.Secrets):
        self._secrets = secrets

    def get(self, name: str) -> str:
        return self._secrets.get_secret(name)


def find(name: str, start: Path | None = None) -> Path:
    """The folder of the shareable submodule ``name``. ``start`` is the folder of the part."""
    try:
        return dependencies.find(name, start)
    except dependencies.DependencyError as exc:
        raise SecretError(str(exc)) from None


def open_secrets(base_dir: Path, credentials: JsonObject, names: Sequence[str] | None = None,
                 environ: MutableMapping[str, str] | None = None) -> ProxySecrets:
    """Open the secrets of the ``credentials`` section, or only ``names``. ``base_dir`` is the folder of the part.

    An empty value in the configuration means: not given, e.g. an empty vault or vault entry.
    """
    secrets = credentials.get("secrets", {})
    if not isinstance(secrets, dict):
        raise SecretError("credentials.secrets must be a mapping")
    refs: dict[str, object] = {}
    for name, ref in secrets.items():
        if names is None or name in names:
            refs[name] = {k: v for k, v in ref.items() if v != ""} if isinstance(ref, dict) else ref
    section: dict[str, object] = {"secrets": refs}
    for key in ("vault", "vaultkeeper"):
        value = credentials.get(key)
        if value not in (None, ""):
            section[key] = value
    return ProxySecrets(secrets_proxy.open_secrets(section, lambda name: find(name, base_dir), environ))


def resolve_path(base_dir: Path, value: str) -> Path:
    """Resolve a path from a configuration file. A relative path starts at ``base_dir``."""
    path = Path(value)
    if not path.is_absolute():
        path = (Path(base_dir) / path).resolve()
    return path
