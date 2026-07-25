"""LicenseSigner — asymmetric cryptographic signing for software licenses.

Uses RSA key pairs (RS256) to sign license payloads.  The private key stays
on the server; the public key can be exported for desktop-side verification
later.

Key Management:
    - Private/public keys can be provided via environment variables
      (LICENSE_PRIVATE_KEY, LICENSE_PUBLIC_KEY) or file paths
      (LICENSE_PRIVATE_KEY_PATH, LICENSE_PUBLIC_KEY_PATH).
    - If no keys are configured, a key pair is generated at startup for
      development convenience.  In production, keys MUST be provided via
      env or file.

Replaceability:
    The signer is designed as a replaceable component.  Swap RSA for Ed25519
    or an HSM-backed signer by implementing the same sign()/verify() interface.
"""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.asymmetric.rsa import (
    RSAPrivateKey,
    RSAPublicKey,
)
from cryptography.exceptions import InvalidSignature

from app.config.settings import get_settings


class LicenseSigner:
    """Asymmetric license signing service.

    Provides:
        sign(payload: dict) -> str   — Returns base64-encoded signature.
        verify(payload: dict, signature: str) -> bool
        get_public_key_pem() -> str  — Export public key for client-side verification.
    """

    _private_key: RSAPrivateKey | None = None
    _public_key: RSAPublicKey | None = None
    _instance: LicenseSigner | None = None

    def __new__(cls) -> LicenseSigner:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._load_keys()
        return cls._instance

    # ── Key Loading ───────────────────────────────────────────

    def _load_keys(self) -> None:
        """Load or generate the RSA key pair."""
        settings = get_settings()

        private_pem = self._read_private_key(settings)
        public_pem = self._read_public_key(settings)

        if private_pem is not None:
            self._private_key = serialization.load_pem_private_key(
                private_pem.encode() if isinstance(private_pem, str) else private_pem,
                password=None,
            )
            self._public_key = self._private_key.public_key()
        elif public_pem is not None:
            self._public_key = serialization.load_pem_public_key(
                public_pem.encode() if isinstance(public_pem, str) else public_pem,
            )
            self._private_key = None
        else:
            # Development fallback: generate ephemeral key pair
            self._private_key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=2048,
            )
            self._public_key = self._private_key.public_key()

    @staticmethod
    def _read_private_key(settings) -> str | None:
        if settings.LICENSE_PRIVATE_KEY:
            return settings.LICENSE_PRIVATE_KEY
        if settings.LICENSE_PRIVATE_KEY_PATH:
            path = settings.LICENSE_PRIVATE_KEY_PATH
            if os.path.isfile(path):
                with open(path, "r") as f:
                    return f.read()
        return None

    @staticmethod
    def _read_public_key(settings) -> str | None:
        if settings.LICENSE_PUBLIC_KEY:
            return settings.LICENSE_PUBLIC_KEY
        if settings.LICENSE_PUBLIC_KEY_PATH:
            path = settings.LICENSE_PUBLIC_KEY_PATH
            if os.path.isfile(path):
                with open(path, "r") as f:
                    return f.read()
        return None

    # ── Signing ───────────────────────────────────────────────

    @staticmethod
    def _canonicalize(payload: dict[str, Any]) -> bytes:
        """Serialize payload to a deterministic JSON string for signing."""
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

    def sign(self, payload: dict[str, Any]) -> str:
        """Sign a license payload and return a base64-encoded signature.

        Raises:
            RuntimeError: If no private key is available.
        """
        if self._private_key is None:
            raise RuntimeError("No private key available for signing")
        data = self._canonicalize(payload)
        signature = self._private_key.sign(
            data,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.MAX_LENGTH,
            ),
            hashes.SHA256(),
        )
        return base64.b64encode(signature).decode("utf-8")

    def verify(self, payload: dict[str, Any], signature: str) -> bool:
        """Verify a license signature. Returns True if valid, False otherwise."""
        if self._public_key is None:
            return False
        try:
            data = self._canonicalize(payload)
            sig_bytes = base64.b64decode(signature)
            self._public_key.verify(
                sig_bytes,
                data,
                padding.PSS(
                    mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=padding.PSS.MAX_LENGTH,
                ),
                hashes.SHA256(),
            )
            return True
        except (InvalidSignature, ValueError, Exception):
            return False

    def get_public_key_pem(self) -> str:
        """Export the public key as PEM string for client-side verification."""
        if self._public_key is None:
            raise RuntimeError("No public key available")
        return self._public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("utf-8")

    @classmethod
    def reset(cls) -> None:
        """Reset the singleton (useful for tests)."""
        cls._instance = None
        cls._private_key = None
        cls._public_key = None
