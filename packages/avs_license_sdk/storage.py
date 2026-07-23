"""Secure local storage for license data.

Persists encrypted license information to a JSON file in the user's
home directory. The file is encrypted using the device fingerprint
so that it cannot be copied to another machine.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from . import crypto
from .exceptions import StorageError
from .models import LicenseInfo

logger = logging.getLogger("avs_license_sdk.storage")

DEFAULT_STORAGE_DIR = Path.home() / ".avs" / "license"


class SecureStorage:
    """Encrypted local storage for license data."""

    def __init__(
        self,
        fingerprint: str,
        storage_dir: Path | None = None,
        filename: str = "license.dat",
    ) -> None:
        self._fingerprint = fingerprint
        self._dir = storage_dir or DEFAULT_STORAGE_DIR
        self._path = self._dir / filename

    @property
    def path(self) -> Path:
        return self._path

    def _ensure_dir(self) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(f"Cannot create storage directory: {exc}") from exc

    def save(self, data: LicenseInfo) -> None:
        """Encrypt and persist license data to disk."""
        try:
            self._ensure_dir()
            json_str = data.model_dump_json()
            encrypted = crypto.encrypt(json_str, self._fingerprint)
            self._path.write_text(encrypted, encoding="utf-8")
            logger.debug("License data saved to %s", self._path)
        except StorageError:
            raise
        except Exception as exc:
            raise StorageError(f"Failed to save license data: {exc}") from exc

    def load(self) -> LicenseInfo | None:
        """Load and decrypt license data from disk.

        Returns:
            LicenseInfo if data exists and is valid, None otherwise.
        """
        if not self._path.exists():
            logger.debug("No license file found at %s", self._path)
            return None
        try:
            encrypted = self._path.read_text(encoding="utf-8")
            plaintext = crypto.decrypt(encrypted, self._fingerprint)
            data = json.loads(plaintext)
            return LicenseInfo.model_validate(data)
        except ValueError as exc:
            logger.warning("License file could not be decrypted: %s", exc)
            return None
        except Exception as exc:
            logger.warning("Failed to load license data: %s", exc)
            return None

    def delete(self) -> None:
        """Remove the license file from disk."""
        try:
            if self._path.exists():
                self._path.unlink()
                logger.debug("License file deleted: %s", self._path)
        except OSError as exc:
            raise StorageError(f"Failed to delete license file: {exc}") from exc

    def exists(self) -> bool:
        """Check if a license file exists."""
        return self._path.exists()
