"""Passwords, sealing and signed tokens. Ported from Sourcewell's `core/crypto.py`.

- **Passwords:** scrypt from the standard library, stored as `scrypt$<salt hex>$<hash hex>`.
- **Sealing:** Fernet (AES-128-CBC with an HMAC), for session cookies and for provider keys and
  OAuth tokens at rest. Fernet stamps the time, so a cookie can be refused once it's too old.
- **Signing:** HMAC-SHA256 over a payload, for the links in account mail and, later, unsubscribe
  links. The payload is readable; only its integrity is protected.

Every key is derived from `SECRET_KEY` with a purpose label, so a value sealed for one use can't
be opened as another (a session cookie is not a valid provider secret, and so on).
"""

import base64
import hashlib
import hmac
import os
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken

from app.settings import get_settings

Purpose = Literal["session", "secret"]

# --- passwords -------------------------------------------------------------------------------

_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "maxmem": 2**26, "dklen": 32}


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Check a password against a stored hash. A malformed hash is a failed check, not an error,
    so one corrupted row reads as a wrong password rather than a 500."""
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    try:
        salt = bytes.fromhex(parts[1])
    except ValueError:
        return False
    dk = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return hmac.compare_digest(dk.hex(), parts[2])


# --- keys ------------------------------------------------------------------------------------


def _key(purpose: str) -> bytes:
    secret = get_settings().secret_key.encode()
    return hmac.new(secret, f"parley:{purpose}".encode(), hashlib.sha256).digest()


def _fernet(purpose: Purpose) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_key(f"fernet:{purpose}")))


# --- sealing ---------------------------------------------------------------------------------


class Unsealable(Exception):
    """The value was tampered with, sealed under another key or purpose, or is too old."""


def seal(value: str, *, purpose: Purpose = "secret") -> bytes:
    return _fernet(purpose).encrypt(value.encode())


def unseal(token: bytes, *, purpose: Purpose = "secret", ttl_seconds: int | None = None) -> str:
    try:
        return _fernet(purpose).decrypt(token, ttl=ttl_seconds).decode()
    except (InvalidToken, ValueError) as e:
        raise Unsealable from e


# --- signing ---------------------------------------------------------------------------------


def sign(payload: str) -> str:
    """`base64url(payload).mac`, a self-contained signed token."""
    mac = hmac.new(_key("sign"), payload.encode(), hashlib.sha256).hexdigest()
    body = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return f"{body}.{mac}"


def verify(token: str) -> str | None:
    """The payload if the signature is valid, else None."""
    body, dot, mac = token.rpartition(".")
    if not dot:
        return None
    try:
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return None
    expected = hmac.new(_key("sign"), payload.encode(), hashlib.sha256).hexdigest()
    return payload if hmac.compare_digest(expected, mac) else None
