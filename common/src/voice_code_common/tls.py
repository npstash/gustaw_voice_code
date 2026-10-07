"""TLS for the HTTPS connection between the parts (DESIGN.md, section 12.1)."""
from __future__ import annotations

import contextlib
import os
import ssl
import subprocess
import sys
import uuid
from pathlib import Path


def client_context(ca_file: Path) -> ssl.SSLContext:
    """Trust only the committed server certificate. Do not check the host name."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cafile=str(ca_file))
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    return context


def public_context() -> ssl.SSLContext:
    """TLS for public services (Discord, Hugging Face): the certificate check of the OS.

    On Windows, Python cannot get a root certificate that the OS has not loaded
    yet. The verifier of the OS gets it. truststore gives Python that verifier.
    """
    import truststore

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _restrict_to_owner(path: Path) -> None:
    """Give access to the file only to the account that runs this process."""
    if sys.platform == "win32":
        user = os.environ.get("USERNAME", "")
        domain = os.environ.get("USERDOMAIN", "")
        account = f"{domain}\\{user}" if domain else user
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{account}:F"],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        os.chmod(path, 0o600)


def server_context(cert_file: Path, key_pem: str, scratch_dir: Path) -> ssl.SSLContext:
    """Load the certificate and the private key from the vault.

    Python reads a key only from a file. Write the key to a file that only
    this account can read, load it, then delete the file at once.
    """
    scratch_dir = Path(scratch_dir)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    key_file = scratch_dir / f"key-{uuid.uuid4().hex}.pem"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        _restrict_to_owner(key_file)
        with key_file.open("w", encoding="ascii") as handle:
            handle.write(key_pem)
        context.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    finally:
        with contextlib.suppress(FileNotFoundError):
            key_file.unlink()
    return context
