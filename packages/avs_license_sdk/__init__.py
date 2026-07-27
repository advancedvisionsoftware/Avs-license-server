"""AVS License SDK — production-ready licensing client for desktop applications.

Usage:
    from avs_license_sdk import LicenseClient

    client = LicenseClient(server_url="http://localhost:8000")
    client.activate(license_key="AVS-XXXX", email="user@example.com")
    if client.is_licensed():
        # Application is licensed
        ...
"""

from __future__ import annotations

from .client import LicenseClient
from .exceptions import (
    ActivationFailedError,
    DeviceLimitExceededError,
    InvalidLicenseError,
    LicenseError,
    LicenseExpiredError,
    LicenseSuspendedError,
    NetworkUnavailableError,
    OfflineGraceExpiredError,
    StorageError,
    ValidationError,
    WrongDeviceError,
)
from .fingerprint import generate_fingerprint, generate_fingerprint_for_testing
from .models import (
    LicenseInfo,
    LicenseStatus,
    StatusResult,
    SyncResponse,
    SyncCustomerInfo,
    SyncSubscriptionInfo,
    SyncLicenseInfo,
    SyncDeviceInfo,
)
from .offline import OfflineManager
from .storage import SecureStorage
from .updater import LicenseUpdater

__version__ = "1.0.0"

__all__ = [
    "LicenseClient",
    "LicenseInfo",
    "LicenseStatus",
    "StatusResult",
    "SyncResponse",
    "SyncCustomerInfo",
    "SyncSubscriptionInfo",
    "SyncLicenseInfo",
    "SyncDeviceInfo",
    "OfflineManager",
    "SecureStorage",
    "LicenseUpdater",
    "generate_fingerprint",
    "generate_fingerprint_for_testing",
    # Exceptions
    "LicenseError",
    "InvalidLicenseError",
    "ActivationFailedError",
    "DeviceLimitExceededError",
    "WrongDeviceError",
    "NetworkUnavailableError",
    "OfflineGraceExpiredError",
    "LicenseExpiredError",
    "LicenseSuspendedError",
    "StorageError",
    "ValidationError",
]
