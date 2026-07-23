"""Typed exceptions for the AVS License SDK."""

from __future__ import annotations


class LicenseError(Exception):
    """Base exception for all SDK errors."""

    def __init__(self, message: str = "", *, error_code: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code

    def __str__(self) -> str:
        return self.message or self.__class__.__name__


class InvalidLicenseError(LicenseError):
    """The license key is invalid or not found on the server."""


class ActivationFailedError(LicenseError):
    """Activation failed for a reason other than device limit or wrong device."""


class DeviceLimitExceededError(LicenseError):
    """The maximum number of devices for this license has been reached."""


class WrongDeviceError(LicenseError):
    """The device fingerprint does not match the registered device."""


class NetworkUnavailableError(LicenseError):
    """No network connection is available to reach the licensing server."""


class OfflineGraceExpiredError(LicenseError):
    """The offline grace period has expired and online validation is required."""


class LicenseExpiredError(LicenseError):
    """The license has expired."""


class LicenseSuspendedError(LicenseError):
    """The license has been revoked/suspended."""


class StorageError(LicenseError):
    """Failed to read or write local license storage."""


class ValidationError(LicenseError):
    """License validation failed."""
