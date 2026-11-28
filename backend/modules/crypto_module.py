"""Symmetric encryption for secrets stored at rest (e.g. BYOM API keys).

Keeps the raw `APP_ENCRYPTION_KEY` out of the database: values are encrypted
with Fernet (AES-128-CBC + HMAC). The configured key is any string, so it is
hashed to the 32-byte key Fernet requires.

Pure helper, no DB or HTTP; callers (the platform service) persist the result.
"""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from config.config import settings


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.security.encryption_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a secret; returns '' unchanged for an empty value."""
    if not plaintext:
        return ""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    """Decrypt a value produced by `encrypt_secret`; '' if empty or unreadable."""
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def last4(plaintext: str) -> str:
    """Non-reversible hint for display, e.g. '••••a1b2'. Never returns the key."""
    if not plaintext:
        return ""
    tail = plaintext[-4:] if len(plaintext) >= 4 else plaintext
    return "\u2022\u2022\u2022\u2022" + tail
