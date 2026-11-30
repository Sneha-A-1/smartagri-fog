"""Password hashing (scrypt, standard library) and JWT access tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import UTC, datetime, timedelta

import jwt

# OWASP Password Storage Cheat Sheet: scrypt with N = 2^17, r = 8, p = 1 where Argon2id is unavailable.
# The parameters are stored in each hash ("scrypt$ln=17,r=8,p=1$salt$digest"), so they can be raised later;
# hashes in the older format ("scrypt$salt$digest", N = 2^14) still verify and are replaced at the next login.
LOG_N = int(os.environ.get("SMARTAGRI_SCRYPT_LOG_N", "17"))  # tests may lower it for speed
R, P = 8, 1
_LEGACY = (14, 8, 1)


def _scrypt(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**log_n, r=r, p=p, dklen=32, maxmem=256 * 2**log_n * r * p + 2**20
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, LOG_N, R, P)
    return f"scrypt$ln={LOG_N},r={R},p={P}$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def _parse(stored: str) -> tuple[tuple[int, int, int], bytes, bytes] | None:
    parts = stored.split("$")
    try:
        if len(parts) == 3 and parts[0] == "scrypt":  # older format
            return _LEGACY, base64.b64decode(parts[1]), base64.b64decode(parts[2])
        if len(parts) == 4 and parts[0] == "scrypt":
            kv = dict(x.split("=", 1) for x in parts[1].split(","))
            return (int(kv["ln"]), int(kv["r"]), int(kv["p"])), base64.b64decode(parts[2]), base64.b64decode(parts[3])
    except (ValueError, KeyError):
        return None
    return None


def verify_password(password: str, stored: str | None) -> bool:
    parsed = _parse(stored) if stored else None
    if parsed is None:
        return False
    (log_n, r, p), salt, digest = parsed
    return hmac.compare_digest(_scrypt(password, salt, log_n, r, p), digest)


def hash_parameters(stored: str | None) -> tuple[int, int, int] | None:
    parsed = _parse(stored) if stored else None
    return parsed[0] if parsed else None


def needs_rehash(stored: str | None) -> bool:
    """True when the hash uses weaker parameters than the current ones."""
    params = hash_parameters(stored)
    return params is not None and params < (LOG_N, R, P)


def create_access_token(user_id: str, secret: str, minutes: int) -> str:
    now = datetime.now(UTC)
    payload = {"sub": user_id, "iat": now, "exp": now + timedelta(minutes=minutes)}
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(token: str, secret: str) -> str | None:
    try:
        return str(jwt.decode(token, secret, algorithms=["HS256"])["sub"])
    except jwt.PyJWTError:
        return None
