"""TOTP (RFC 6238) two-factor authentication — stdlib only.

Implements the same algorithm Google Authenticator / Authy / 1Password
use, so no third-party dependency is required:

- ``generate_secret`` — new base32 secret for an account.
- ``provisioning_uri`` — ``otpauth://`` URI for QR-code enrolment.
- ``verify_totp`` — check a 6-digit code with ±1 step clock drift.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

TOTP_PERIOD = 30
TOTP_DIGITS = 6
#: Accept codes from the previous/current/next 30s window (clock drift).
TOTP_DRIFT_STEPS = 1


def generate_secret() -> str:
    """Return a new base32-encoded TOTP secret (160 bits)."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    """Compute an HOTP code for the given counter value."""
    # Pad the base32 secret to a multiple of 8 chars before decoding.
    padded = secret.upper() + "=" * (-len(secret) % 8)
    key = base64.b32decode(padded)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code % (10**TOTP_DIGITS)).zfill(TOTP_DIGITS)


def verify_totp(secret: str | None, code: str | None) -> bool:
    """Verify a user-supplied TOTP code against the stored secret.

    Accepts codes within ``TOTP_DRIFT_STEPS`` of the current window so
    minor clock skew on the user's device doesn't lock them out.
    """
    if not secret or not code:
        return False
    code = code.strip().replace(" ", "")
    if not code.isdigit():
        return False
    counter = int(time.time()) // TOTP_PERIOD
    for step in range(-TOTP_DRIFT_STEPS, TOTP_DRIFT_STEPS + 1):
        if hmac.compare_digest(_hotp(secret, counter + step), code):
            return True
    return False


def provisioning_uri(secret: str, account_name: str, issuer: str = "AVS Shield") -> str:
    """Build an ``otpauth://`` URI suitable for QR-code enrolment."""
    label = f"{quote(issuer)}:{quote(account_name)}"
    return (
        f"otpauth://totp/{label}"
        f"?secret={secret}&issuer={quote(issuer)}"
        f"&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )
