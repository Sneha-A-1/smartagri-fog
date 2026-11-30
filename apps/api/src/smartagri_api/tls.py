"""Encryption in transit for the local network: a self-signed certificate, and what the current one covers.

A self-signed certificate encrypts the connection between your laptop and devices or browsers on the same
network. It is not trusted by browsers automatically (they show a warning once), so devices should pin it: check
its SHA-256 fingerprint, or pass the certificate file to the HTTPS client. For a public address use a certificate
from a certificate authority instead.
"""

from __future__ import annotations

import contextlib
import ipaddress
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

CERT_NAME, KEY_NAME = "smartagri-cert.pem", "smartagri-key.pem"


def local_names() -> list[str]:
    """localhost, 127.0.0.1, this computer's name and its LAN addresses (best effort)."""
    names = {"localhost", "127.0.0.1"}
    try:
        host = socket.gethostname()
        names.add(host)
        for info in socket.getaddrinfo(host, None, family=socket.AF_INET):
            names.add(info[4][0])
    except OSError:
        pass
    try:  # the address used for outgoing traffic; no packet is sent by a UDP connect
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            names.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(names)


def make_self_signed(folder: Path, names: list[str] | None = None, days: int = 365) -> dict[str, Any]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    names = names or local_names()
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SmartAgri-Fog (local)")])
    sans: list[x509.GeneralName] = []
    for n in names:
        try:
            sans.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            sans.append(x509.DNSName(n))
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    folder.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = folder / CERT_NAME, folder / KEY_NAME
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    with contextlib.suppress(OSError):  # owner only (no effect on Windows, where the user folder is private)
        key_path.chmod(0o600)
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return {"certfile": str(cert_path), "keyfile": str(key_path), **certificate_status(cert_path)}


def certificate_status(path: Path) -> dict[str, Any]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    try:
        cert = x509.load_pem_x509_certificate(Path(path).read_bytes())
    except (OSError, ValueError) as exc:
        return {"error": f"Cannot read the certificate: {exc}"}
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = [str(v) for v in san.get_values_for_type(x509.DNSName)] + [
            str(v) for v in san.get_values_for_type(x509.IPAddress)
        ]
    except x509.ExtensionNotFound:
        names = []
    end = cert.not_valid_after_utc
    return {
        "subject": cert.subject.rfc4514_string(),
        "self_signed": cert.issuer == cert.subject,
        "names": names,
        "not_after": end.isoformat(),
        "days_left": (end - datetime.now(UTC)).days,
        "sha256": cert.fingerprint(hashes.SHA256()).hex(":").upper(),
    }
