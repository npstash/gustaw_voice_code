"""The secrets of the process: the credential store of maya-auth.

The configuration has this section::

    credentials:
      vault: ""      # the vault
      socket: ""     # the socket of the credential daemon; empty: no daemon
      secrets:
        <name>: {system: "<system>", key: "<secret key>", env: "<VARIABLE>"}

The local file of the host gives the vault and the system of each secret. A process makes one
store and preloads each configured secret one time, at the start. A missing secret raises
SecretNotFoundError.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from maya_auth import CredentialStore, CredentialStoreError, CredentialStoreFactory

from gustaw_voice_code_voice_client import config as cfg
from gustaw_voice_code_voice_client.jsontypes import JsonValue


@dataclass(frozen=True)
class SecretRef:
    """One secret of ``credentials.secrets``: the system and the key in the vault, and the environment variable."""
    system: str
    key: str
    env: str = ""


@dataclass(frozen=True)
class Credentials:
    """The ``credentials`` section. An empty ``socket``: no credential daemon, or AUTH_TRANSPORT_SOCKET."""
    vault: str = ""
    socket: str = ""
    secrets: Mapping[str, SecretRef] = field(default_factory=dict)


def secret_ref(value: JsonValue) -> SecretRef:
    """The secret reference of a checked configuration value."""
    fields = cfg.as_str_map("secret", value)
    return SecretRef(system=fields["system"], key=fields["key"], env=fields.get("env", ""))


def from_config(conf: cfg.ConfigFile, extra_refs: Mapping[str, str] | None = None) -> Credentials:
    """The ``credentials`` section. ``extra_refs`` maps the name of a secret of a front end to its configuration key."""
    refs = {name: secret_ref(value) for name, value in conf.section("credentials.secrets").items()}
    for name, key in (extra_refs or {}).items():
        refs[name] = secret_ref(conf.get(key))
    return Credentials(vault=conf.get_str("credentials.vault"), socket=conf.get_str("credentials.socket"),
                       secrets=refs)


def preload(store: CredentialStore, creds: Credentials) -> None:
    """Preload each secret of ``creds`` into ``store``. A missing secret raises SecretNotFoundError."""
    with store.preload() as block:
        for ref in creds.secrets.values():
            block.read(vault=creds.vault, system=ref.system, key=ref.key, env=ref.env or None)


class Secrets:
    """The secrets of ``creds`` in the credential store of the process, by the name of the secret."""

    def __init__(self, store: CredentialStore, creds: Credentials):
        self._store = store
        self._creds = creds

    def get(self, name: str) -> str:
        ref = self._creds.secrets.get(name)
        if ref is None:
            raise CredentialStoreError(f"credentials.secrets has no secret '{name}'")
        return self._store.get_secret(vault=self._creds.vault, system=ref.system, key=ref.key)


def open_secrets(creds: Credentials) -> Secrets:
    """Make the one credential store of the process and preload each secret of ``creds``."""
    store = CredentialStoreFactory.default(socket=creds.socket)
    preload(store, creds)
    return Secrets(store, creds)


__all__ = ["CredentialStoreError", "Credentials", "SecretRef", "Secrets", "from_config", "open_secrets", "preload"]
