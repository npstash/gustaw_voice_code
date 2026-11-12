"""Git credential helper for the working repository (SRS.md, REQ-121; DESIGN.md, section 6.1).

Git starts this script with the operation as the argument: get, store or erase.
For get, write the GitHub token from the vault entry that claude.git_credentials names.
Log the entry name. Never log the value.
"""
from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TextIO

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_code_server import settings  # noqa: E402
from voice_code_common.config import ConfigFile, StartValues  # noqa: E402
from voice_code_common import logs, vault  # noqa: E402


def read_request(stream: Iterable[str]) -> dict[str, str]:
    request: dict[str, str] = {}
    for line in stream:
        line = line.rstrip("\r\n")
        if not line:
            break
        key, _, value = line.partition("=")
        request[key] = value
    return request


def answer(operation: str, stdin: Iterable[str] = sys.stdin, stdout: TextIO = sys.stdout,
           config: ConfigFile | StartValues | None = None,
           secrets_factory: Callable[[str, str], tuple[str, str]] | None = None) -> int:
    request = read_request(stdin)
    if operation != "get":
        return 0
    log = logs.get("claude_session")
    conf = config or settings.load()
    entry = conf.get_str("claude.git_credentials.entry")
    key = conf.get_str("claude.git_credentials.key")
    try:
        if secrets_factory is not None:
            token, username = secrets_factory(entry, key)
        else:
            credstore = vault.load_credstore(vault.vault_tool(settings.PROJECT))
            # The vault home from the start of the server: credentials.* applies at restart.
            home = os.environ.get("VOICE_CODE_VAULT_HOME") or vault.find(
                conf.get_str("credentials.vault"), settings.PROJECT)
            credential = credstore.get_credential(entry, vault_home=home)
            token = credential.secrets().get(key, "")
            username = credential.secrets().get("username", "")
    except Exception as exc:  # noqa: BLE001
        log.error("Git credentials: the vault entry '%s' is not available: %s", entry, exc)
        return 1
    if not token:
        log.error("Git credentials: the vault entry '%s' has no value for '%s'", entry, key)
        return 1
    log.info("Git credentials from the vault entry '%s' for %s://%s", entry,
             request.get("protocol", "?"), request.get("host", "?"))
    stdout.write(f"username={username or 'x-access-token'}\npassword={token}\n")
    stdout.flush()
    return 0


def main(argv: list[str]) -> int:
    root = logging.getLogger(logs.ROOT)
    root.setLevel(logging.INFO)
    root.propagate = False
    settings.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logs.add_handler(logging.FileHandler(settings.LOG_FILE, encoding="utf-8"))
    return answer(argv[1] if len(argv) > 1 else "")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
