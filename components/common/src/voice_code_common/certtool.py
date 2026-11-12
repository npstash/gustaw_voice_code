"""Make a new key pair for the Claude server (DESIGN.md, section 9.2).

Write the certificate and the private key as config/config.yaml of the project common says.
Write the private key directly to the vault. Never show the key.

Usage: run.sh cert [--vault-home DIR] [--entry NAME] [--cert FILE] [--days N]

The clone key of this clone opens the vault. Without it, the vault tool asks for the
passphrase, but only in an interactive terminal.
"""
from __future__ import annotations

import argparse
import datetime
import ipaddress
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from . import config as cfg
from . import vault

PROJECT = Path(__file__).resolve().parents[2]
CONFIG_FILE = PROJECT / "config" / "config.yaml"
VALIDATORS = {
    "cert.file": lambda v: None,
    "credentials.vault": lambda v: None,
    "credentials.secrets.tls_private_key": cfg.secret_ref,
}
HOST_NAMES = ["nuc15", "localhost"]
ADDRESSES = ["127.0.0.1"]


def make_key_pair(days: int = 3650) -> tuple[bytes, str]:
    """Return (certificate PEM, private key PEM). The key is ECDSA P-256."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "voice-code-server")])
    now = datetime.datetime.now(datetime.timezone.utc)
    alt = [x509.DNSName(h) for h in HOST_NAMES] + [x509.IPAddress(ipaddress.ip_address(a)) for a in ADDRESSES]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(alt), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(
            digital_signature=True, key_encipherment=False, content_commitment=False,
            data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=False,
            encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()).decode("ascii")
    return cert_pem, key_pem


def write_key_to_vault(key_pem: str, vault_home: Path, entry: str, key_name: str) -> None:
    credstore = vault.load_credstore(vault.vault_tool(PROJECT))
    store = credstore.Store(vault_home, interactive=sys.stdin is not None and sys.stdin.isatty())
    store.set_system(entry, authority_info=["Private TLS key of the Voice Code server"],
                     secrets={key_name: key_pem})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--vault-home", type=Path, help="default: credentials.vault of the configuration")
    parser.add_argument("--entry", help="default: credentials.secrets.tls_private_key of the configuration")
    parser.add_argument("--cert", type=Path, help="default: cert.file of the configuration")
    parser.add_argument("--days", type=int, default=3650)
    parser.add_argument("--config", type=Path, default=CONFIG_FILE, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        conf = cfg.ConfigFile(args.config, VALIDATORS)
        key_name = conf.get_str("credentials.secrets.tls_private_key.key")
        entry: str = args.entry or conf.get_str("credentials.secrets.tls_private_key.entry")
        vault_home: Path = args.vault_home or vault.find(conf.get_str("credentials.vault"), PROJECT)
        cert: Path = args.cert or vault.resolve_path(PROJECT, conf.get_str("cert.file"))
    except (cfg.ConfigError, vault.SecretError) as exc:
        parser.error(str(exc))
    cert_pem, key_pem = make_key_pair(args.days)
    write_key_to_vault(key_pem, vault_home, entry, key_name)
    cert.parent.mkdir(parents=True, exist_ok=True)
    cert.write_bytes(cert_pem)
    print(f"Certificate written to {cert}")
    print(f"Private key written to the vault entry '{entry}' in {vault_home}")
    print("Commit the certificate and the vault change. Then restart both parts.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
