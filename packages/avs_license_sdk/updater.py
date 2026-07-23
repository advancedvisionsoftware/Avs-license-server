"""Background updater for automatic license refresh.

Runs in a daemon thread and periodically refreshes the license
when the network is available. Also provides a one-shot refresh
that can be called on startup.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

logger = logging.getLogger("avs_license_sdk.updater")

DEFAULT_REFRESH_INTERVAL_HOURS = 24


class LicenseUpdater:
    """Background thread that refreshes the license periodically."""

    def __init__(
        self,
        client: "LicenseClient",  # type: ignore[name-defined]
        interval_hours: int = DEFAULT_REFRESH_INTERVAL_HOURS,
    ) -> None:
        self._client = client
        self._interval_seconds = interval_hours * 3600
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        """Start the background refresh thread."""
        if self._thread and self._thread.is_alive():
            logger.debug("Updater already running")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="avs-license-updater")
        self._thread.start()
        logger.debug("License updater started (interval=%dh)", self._interval_seconds // 3600)

    def stop(self) -> None:
        """Signal the background thread to stop."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        logger.debug("License updater stopped")

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._client.refresh()
                logger.debug("Background refresh completed")
            except Exception as exc:
                logger.debug("Background refresh failed: %s", exc)
            self._stop_event.wait(self._interval_seconds)

    def refresh_now(self) -> bool:
        """Trigger an immediate refresh.

        Returns:
            True if refresh succeeded, False otherwise.
        """
        try:
            self._client.refresh()
            return True
        except Exception as exc:
            logger.debug("Immediate refresh failed: %s", exc)
            return False

    def should_refresh(self) -> bool:
        """Check if a refresh is needed based on last refresh time."""
        info = self._client._storage.load()
        if info is None or info.last_refreshed is None:
            return True
        now = datetime.now(timezone.utc)
        last = info.last_refreshed
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        elapsed = (now - last).total_seconds()
        return elapsed >= self._interval_seconds
