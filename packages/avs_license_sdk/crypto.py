"""Encryption utilities for secure local license storage.

Uses the Fernet symmetric encryption scheme from the ``cryptography`` package
when available. Falls back to a simple obfuscation layer if the package is
not installed, logging a warning.

The encryption key is derived from the machine fingerprint so that stored
data is bound to the current device.
"""

from __future__ import annotations

import base64
import hashlib
import logging

logger = logging.getLogger("avs_license_sdk.crypto")

try:
    from cryptography.fernet import Fernet

    _HAS_CRYPTO = True
except ImportError:
    _HAS_CRYPTO = False
    logger.warning(
        "cryptography package not found — local storage will use "
        "basic obfuscation instead of Fernet encryption. "
        "Install with: pip install cryptography"
    )


def _derive_key(fingerprint: str) -> bytes:
    """Derive a Fernet-compatible key from the device fingerprint."""
    digest = hashlib.sha256(fingerprint.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt(data: str, fingerprint: str) -> str:
    """Encrypt a string using the device fingerprint as the key.

    Args:
        data: Plaintext string to encrypt.
        fingerprint: Device fingerprint used to derive the key.

    Returns:
        Encrypted string (base64-encoded).
    """
    if _HAS_CRYPTO:
        key = _derive_key(fingerprint)
        token = Fernet(key).encrypt(data.encode("utf-8"))
        return token.decode("utf-8")
    # Fallback: base64 obfuscation (NOT secure, just prevents casual reading)
    raw = data.encode("utf-8")
    key_bytes = fingerprint.encode("utf-8")[:32]
    xored = bytes(b ^ key_bytes[i % len(key_bytes)] for i, b in enumerate(raw))
    return base64.b64encode(xored).decode("utf-8")


def decrypt(token: str, fingerprint: str) -> str:
    """Decrypt a string using the device fingerprint as the key.

    Args:
        token: Encrypted string (base64-encoded).
        fingerprint: Device fingerprint used to derive the key.

    Returns:
        Decrypted plaintext string.

    Raises:
        ValueError: If decryption fails (wrong key or corrupted data).
    """
    if _HAS_CRYPTO:
        key = _derive_key(fingerprint)
        try:
            plaintext = Fernet(key).decrypt(token.encode("utf-8"))
            return plaintext.decode("utf-8")
        except Exception as exc:
            raise ValueError(f"Decryption failed: {exc}") from exc
    # Fallback
    try:
        raw = base64.b64decode(token.encode("utf-8"))
        key_bytes = fingerprint.encode("utf-8")[:32]
        xored = bytes(b ^ key_bytes[i % len(key_bytes)] for i, b in enumerate(raw))
        return xored.decode("utf-8")
    except Exception as exc:
        raise ValueError(f"Decryption failed: {exc}") from exc


def is_secure() -> bool:
    """Return True if Fernet encryption is available."""
    return _HAS_CRYPTO
