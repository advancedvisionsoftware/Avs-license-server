"""Offline validation and grace period management.

Handles the logic for determining whether a license can operate offline
based on the last successful online validation and the configured grace
period.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from .models import LicenseInfo, LicenseStatus

logger = logging.getLogger("avs_license_sdk.offline")


class OfflineManager:
    """Manages offline grace period logic."""

    def __init__(self, grace_days: int = 7) -> None:
        self._grace_days = grace_days

    @property
    def grace_days(self) -> int:
        return self._grace_days

    def set_grace_days(self, days: int) -> None:
        self._grace_days = max(0, days)

    def compute_grace_expiry(self, last_validated: datetime) -> datetime:
        """Compute the grace expiry timestamp from the last validation."""
        if last_validated.tzinfo is None:
            last_validated = last_validated.replace(tzinfo=timezone.utc)
        return last_validated + timedelta(days=self._grace_days)

    def is_within_grace(self, info: LicenseInfo) -> bool:
        """Check if the license is still within the offline grace period."""
        if info.last_validated is None:
            return False

        now = datetime.now(timezone.utc)
        last_val = info.last_validated
        if last_val.tzinfo is None:
            last_val = last_val.replace(tzinfo=timezone.utc)

        grace_expiry = self.compute_grace_expiry(last_val)

        # Also check the server-provided grace_expiry if available
        if info.grace_expiry is not None:
            server_grace = info.grace_expiry
            if server_grace.tzinfo is None:
                server_grace = server_grace.replace(tzinfo=timezone.utc)
            grace_expiry = min(grace_expiry, server_grace)

        return now < grace_expiry

    def grace_remaining_days(self, info: LicenseInfo) -> int:
        """Return remaining grace days, or 0 if expired."""
        if info.last_validated is None:
            return 0

        now = datetime.now(timezone.utc)
        last_val = info.last_validated
        if last_val.tzinfo is None:
            last_val = last_val.replace(tzinfo=timezone.utc)

        grace_expiry = self.compute_grace_expiry(last_val)

        if info.grace_expiry is not None:
            server_grace = info.grace_expiry
            if server_grace.tzinfo is None:
                server_grace = server_grace.replace(tzinfo=timezone.utc)
            grace_expiry = min(grace_expiry, server_grace)

        delta = grace_expiry - now
        return max(0, delta.days)

    def evaluate_offline(self, info: LicenseInfo) -> LicenseStatus:
        """Evaluate license status when offline.

        Returns:
            OFFLINE_GRACE if within grace period,
            VALIDATION_REQUIRED if grace has expired.
        """
        if info.is_expired():
            return LicenseStatus.EXPIRED

        if self.is_within_grace(info):
            logger.debug(
                "Offline grace active — %d days remaining",
                self.grace_remaining_days(info),
            )
            return LicenseStatus.OFFLINE_GRACE

        logger.warning("Offline grace period expired — online validation required")
        return LicenseStatus.VALIDATION_REQUIRED
