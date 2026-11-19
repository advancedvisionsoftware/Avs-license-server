"""Main LicenseClient for the AVS License SDK.

Provides a clean, high-level API for desktop applications to manage
license activation, validation, refresh, deactivation, and offline
grace periods.
"""

from __future__ import annotations

import logging
import platform
from datetime import datetime, timezone
from typing import Any

import httpx

from . import fingerprint as fp_module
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
from .models import (
    ActivateAPIResponse,
    DeactivateAPIResponse,
    LicenseInfo,
    LicenseStatus,
    RefreshAPIResponse,
    StatusResult,
    SyncResponse,
    SyncDeviceInfo,
    UpdateCheckResult,
    UpdateMode,
    ValidateAPIResponse,
)
from .offline import OfflineManager
from .storage import SecureStorage
from .updater import LicenseUpdater

logger = logging.getLogger("avs_license_sdk")


def _ensure_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_error_code(status_code: int, body: Any) -> tuple[str, str]:
    """Extract error_code and detail from an HTTP error response."""
    detail = ""
    error_code = ""
    if isinstance(body, dict):
        detail = body.get("detail", "")
        error_code = body.get("error_code", "")
        if isinstance(detail, dict):
            error_code = detail.get("error_code", "")
            detail = detail.get("detail", "")
    return error_code, str(detail)


def _raise_for_status(status_code: int, body: Any) -> None:
    """Raise the appropriate typed exception based on the HTTP response."""
    error_code, detail = _parse_error_code(status_code, body)

    if status_code == 404:
        raise InvalidLicenseError(detail or "License not found", error_code=error_code or "LICENSE_NOT_FOUND")
    if status_code == 409:
        raise DeviceLimitExceededError(detail or "Maximum devices reached", error_code=error_code or "MAX_DEVICES_REACHED")
    if status_code == 403:
        code = error_code or ""
        if "EMAIL_MISMATCH" in code:
            raise ActivationFailedError(detail or "Email does not match", error_code=code)
        if "LICENSE_REVOKED" in code:
            raise LicenseSuspendedError(detail or "License revoked", error_code=code)
        if "LICENSE_EXPIRED" in code:
            raise LicenseExpiredError(detail or "License expired", error_code=code)
        if "WRONG_DEVICE" in code:
            raise WrongDeviceError(detail or "Wrong device", error_code=code)
        if "PLAN_INACTIVE" in code:
            raise ActivationFailedError(detail or "Plan inactive", error_code=code)
        if "DEVICE_NOT_FOUND" in code:
            raise WrongDeviceError(detail or "Device not found", error_code=code)
        if "PRODUCT_MISMATCH" in code:
            raise ActivationFailedError(detail or "Product mismatch", error_code=code)
        if "PRODUCT_RETIRED" in code:
            raise ActivationFailedError(detail or "Product retired", error_code=code)
        raise LicenseError(detail or "Forbidden", error_code=code)
    if status_code == 426:
        raise ActivationFailedError(detail or "Upgrade required", error_code=error_code or "FORCE_UPGRADE_REQUIRED")
    raise LicenseError(f"Server error (HTTP {status_code}): {detail}", error_code=error_code)


class LicenseClient:
    """High-level license client for AVS desktop applications.

    Example:
        >>> client = LicenseClient(server_url="http://localhost:8000")
        >>> client.activate(license_key="AVS-XXXX", email="user@example.com")
        >>> client.is_licensed()
        True
        >>> client.days_remaining()
        30
    """

    def __init__(
        self,
        server_url: str,
        *,
        fingerprint: str | None = None,
        storage_dir: Any | None = None,
        grace_days: int = 7,
        refresh_interval_hours: int = 24,
        timeout: float = 15.0,
        log_level: int = logging.INFO,
        app_version: str | None = None,
        product_code: str | None = None,
    ) -> None:
        """Initialize the license client.

        Args:
            server_url: Base URL of the AVS License Server.
            fingerprint: Pre-generated device fingerprint. If None, generated automatically.
            storage_dir: Directory for license storage. If None, uses default (~/.avs/license).
            grace_days: Offline grace period in days.
            refresh_interval_hours: Background refresh interval in hours.
            timeout: HTTP request timeout in seconds.
            log_level: Logging verbosity.
            app_version: Application version string sent during activation.
            product_code: Internal code of the product (e.g. AVS_PCOPTIMIZER).
        """
        logging.basicConfig(level=log_level, format="%(name)s: %(message)s")
        logger.setLevel(log_level)

        self._server_url = server_url.rstrip("/")
        self._timeout = timeout
        self._app_version = app_version
        self._product_code = product_code

        if fingerprint:
            self._fingerprint = fingerprint
        else:
            self._fingerprint = fp_module.generate_fingerprint()

        from pathlib import Path
        if storage_dir is not None and not isinstance(storage_dir, Path):
            storage_dir = Path(storage_dir)

        self._storage = SecureStorage(
            fingerprint=self._fingerprint,
            storage_dir=storage_dir,
        )
        self._offline = OfflineManager(grace_days=grace_days)
        self._updater = LicenseUpdater(self, refresh_interval_hours)
        self._http_client = httpx.Client(timeout=timeout)

    @property
    def fingerprint(self) -> str:
        return self._fingerprint

    @property
    def server_url(self) -> str:
        return self._server_url

    def _get(self, endpoint: str, *, params: dict | None = None) -> dict:
        """Make a GET request to the server."""
        url = f"{self._server_url}/api/{endpoint}"
        try:
            response = self._http_client.get(url, params=params)
        except httpx.ConnectError as exc:
            raise NetworkUnavailableError(f"Cannot connect to server: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise NetworkUnavailableError(f"Request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkUnavailableError(f"HTTP error: {exc}") from exc

        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = {"detail": response.text}
            _raise_for_status(response.status_code, body)

        return response.json()

    def _post(self, endpoint: str, payload: dict) -> dict:
        """Make a POST request to the server."""
        url = f"{self._server_url}/api/licenses/{endpoint}"
        try:
            response = self._http_client.post(url, json=payload)
        except httpx.ConnectError as exc:
            raise NetworkUnavailableError(f"Cannot connect to server: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise NetworkUnavailableError(f"Request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkUnavailableError(f"HTTP error: {exc}") from exc

        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = {"detail": response.text}
            _raise_for_status(response.status_code, body)

        return response.json()

    def activate(
        self,
        license_key: str,
        email: str,
        device_name: str | None = None,
        app_version: str | None = None,
    ) -> LicenseInfo:
        """Activate the license on this device.

        Args:
            license_key: The license key string.
            email: Email of the license owner.
            device_name: Human-readable device name.
            app_version: Application version (falls back to client default).

        Returns:
            LicenseInfo with activation results.

        Raises:
            InvalidLicenseError: License key not found.
            ActivationFailedError: Email mismatch or plan inactive.
            DeviceLimitExceededError: Max devices reached.
            WrongDeviceError: Device bound to another license.
            LicenseExpiredError: License has expired.
            LicenseSuspendedError: License has been revoked.
            NetworkUnavailableError: Cannot reach server.
        """
        logger.info("Activating license %s for %s", license_key[:8] + "****", email)

        payload = {
            "email": email,
            "license_key": license_key,
            "device_fingerprint": self._fingerprint,
            "device_name": device_name or platform.node(),
            "app_version": app_version or self._app_version,
            "windows_version": platform.version() if platform.system() == "Windows" else None,
            "product_code": self._product_code,
        }

        data = self._post("activate", payload)
        resp = ActivateAPIResponse.model_validate(data)

        now = datetime.now(timezone.utc)
        info = LicenseInfo(
            license_key=license_key,
            email=email,
            device_fingerprint=self._fingerprint,
            device_name=device_name or platform.node(),
            edition=resp.edition,
            status=resp.license_status,
            expiry=_ensure_aware(resp.expiry),
            grace_expiry=_ensure_aware(resp.grace_expiry),
            remaining_devices=resp.remaining_devices,
            last_validated=now,
            last_refreshed=now,
            activation_success=resp.activation_success,
        )

        self._storage.save(info)
        logger.info("License activated — edition=%s, status=%s", resp.edition, resp.license_status)
        return info

    def validate(self) -> StatusResult:
        """Validate the license online.

        Returns:
            StatusResult with current license status.

        Raises:
            InvalidLicenseError: License not found.
            WrongDeviceError: Device not registered.
            LicenseExpiredError: License expired.
            LicenseSuspendedError: License revoked.
            NetworkUnavailableError: Cannot reach server.
            ValidationError: No local license to validate.
        """
        info = self._storage.load()
        if info is None:
            raise ValidationError("No license found — activate first")

        logger.info("Validating license %s", info.license_key[:8] + "****")

        payload = {
            "license_key": info.license_key,
            "device_fingerprint": self._fingerprint,
            "product_code": self._product_code,
            "app_version": self._app_version,
        }

        data = self._post("validate", payload)
        resp = ValidateAPIResponse.model_validate(data)

        now = datetime.now(timezone.utc)
        info.edition = resp.edition
        info.status = resp.status
        info.expiry = _ensure_aware(resp.expiry)
        info.grace_expiry = _ensure_aware(resp.grace)
        info.last_validated = now
        self._storage.save(info)

        if resp.valid:
            status = LicenseStatus.ACTIVE
            if info.is_expired():
                status = LicenseStatus.EXPIRED
        else:
            status = LicenseStatus.INVALID

        return StatusResult(
            status=status,
            edition=resp.edition,
            expiry=info.expiry,
            grace_expiry=info.grace_expiry,
            days_remaining=info.days_remaining(),
            remaining_devices=info.remaining_devices,
            last_validated=now,
            is_offline=False,
            message="License is valid" if resp.valid else "License is invalid",
        )

    def refresh(self) -> LicenseInfo:
        """Refresh license information from the server.

        Returns:
            Updated LicenseInfo.

        Raises:
            InvalidLicenseError: License not found.
            WrongDeviceError: Device not registered.
            NetworkUnavailableError: Cannot reach server.
            ValidationError: No local license.
        """
        info = self._storage.load()
        if info is None:
            raise ValidationError("No license found — activate first")

        logger.info("Refreshing license %s", info.license_key[:8] + "****")

        payload = {
            "license_key": info.license_key,
            "device_fingerprint": self._fingerprint,
        }

        data = self._post("refresh", payload)
        resp = RefreshAPIResponse.model_validate(data)

        now = datetime.now(timezone.utc)
        info.edition = resp.edition
        info.status = resp.license_status
        info.expiry = _ensure_aware(resp.expiry)
        info.grace_expiry = _ensure_aware(resp.grace_expiry)
        info.max_devices = resp.max_devices
        info.active_devices = resp.active_devices
        info.remaining_devices = resp.remaining_devices
        info.last_refreshed = now
        self._storage.save(info)

        logger.info("License refreshed — status=%s, remaining_devices=%d", resp.license_status, resp.remaining_devices)
        return info

    def deactivate(self) -> bool:
        """Deactivate the license on this device.

        Returns:
            True if deactivation succeeded.

        Raises:
            InvalidLicenseError: License not found.
            WrongDeviceError: Device not found on this license.
            NetworkUnavailableError: Cannot reach server.
            ValidationError: No local license.
        """
        info = self._storage.load()
        if info is None:
            raise ValidationError("No license found — activate first")

        logger.info("Deactivating license %s", info.license_key[:8] + "****")

        payload = {
            "license_key": info.license_key,
            "device_fingerprint": self._fingerprint,
            "email": info.email,  # ownership proof required by the server
        }

        data = self._post("deactivate", payload)
        resp = DeactivateAPIResponse.model_validate(data)

        if resp.success:
            self._storage.delete()
            logger.info("License deactivated and local data removed")
        return resp.success

    def get_status(self) -> StatusResult:
        """Get the current license status.

        Attempts online validation first; falls back to offline grace
        evaluation if the server is unreachable.

        Returns:
            StatusResult with current status.
        """
        info = self._storage.load()
        if info is None:
            return StatusResult(
                status=LicenseStatus.INVALID,
                message="No license found",
            )

        # Try online validation
        try:
            return self.validate()
        except NetworkUnavailableError:
            logger.info("Network unavailable — evaluating offline grace")
            offline_status = self._offline.evaluate_offline(info)
            return StatusResult(
                status=offline_status,
                edition=info.edition,
                expiry=info.expiry,
                grace_expiry=info.grace_expiry,
                days_remaining=info.days_remaining(),
                remaining_devices=info.remaining_devices,
                last_validated=info.last_validated,
                is_offline=True,
                message=self._offline_status_message(offline_status, info),
            )
        except (LicenseExpiredError,):
            return StatusResult(
                status=LicenseStatus.EXPIRED,
                edition=info.edition,
                expiry=info.expiry,
                days_remaining=info.days_remaining(),
                remaining_devices=info.remaining_devices,
                last_validated=info.last_validated,
                message="License has expired",
            )
        except (LicenseSuspendedError,):
            return StatusResult(
                status=LicenseStatus.SUSPENDED,
                edition=info.edition,
                remaining_devices=info.remaining_devices,
                last_validated=info.last_validated,
                message="License has been suspended",
            )
        except (InvalidLicenseError, WrongDeviceError):
            self._storage.delete()
            return StatusResult(
                status=LicenseStatus.INVALID,
                message="License is no longer valid for this device",
            )

    def _offline_status_message(self, status: LicenseStatus, info: LicenseInfo) -> str:
        if status == LicenseStatus.OFFLINE_GRACE:
            days = self._offline.grace_remaining_days(info)
            return f"Offline — grace period active ({days} days remaining)"
        if status == LicenseStatus.VALIDATION_REQUIRED:
            return "Offline grace period expired — online validation required"
        if status == LicenseStatus.EXPIRED:
            return "License has expired"
        return str(status.value)

    def is_licensed(self) -> bool:
        """Check if the license is currently active.

        Returns True for ACTIVE or OFFLINE_GRACE statuses.
        """
        status = self.get_status()
        return status.status in (LicenseStatus.ACTIVE, LicenseStatus.OFFLINE_GRACE)

    def days_remaining(self) -> int | None:
        """Return days remaining until license expiry, or None for lifetime licenses."""
        info = self._storage.load()
        if info is None:
            return None
        return info.days_remaining()

    def remaining_devices(self) -> int:
        """Return the number of additional devices that can be activated."""
        info = self._storage.load()
        if info is None:
            return 0
        return info.remaining_devices

    def offline_status(self) -> str:
        """Return a human-readable offline status description."""
        info = self._storage.load()
        if info is None:
            return "No license found"
        if self._offline.is_within_grace(info):
            days = self._offline.grace_remaining_days(info)
            return f"Offline grace active — {days} days remaining"
        return "Offline grace expired"

    def start_auto_refresh(self) -> None:
        """Start the background auto-refresh thread."""
        self._updater.start()

    def stop_auto_refresh(self) -> None:
        """Stop the background auto-refresh thread."""
        self._updater.stop()

    def startup(self) -> StatusResult:
        """Perform startup sequence: load local license, validate or check grace.

        This should be called on application launch. It:
        1. Loads any existing local license
        2. Attempts online validation
        3. Falls back to offline grace if server is unreachable
        4. Starts background auto-refresh if licensed

        Returns:
            StatusResult with the current license status.
        """
        info = self._storage.load()
        if info is None:
            return StatusResult(
                status=LicenseStatus.INVALID,
                message="No license found — activation required",
            )

        status = self.get_status()

        if status.status in (LicenseStatus.ACTIVE, LicenseStatus.OFFLINE_GRACE):
            self.start_auto_refresh()

        return status

    def close(self) -> None:
        """Clean up resources (stop updater, close HTTP client)."""
        self.stop_auto_refresh()
        self._http_client.close()

    # ── Update / Auto-Update ─────────────────────────────────

    def check_for_updates(
        self,
        *,
        channel: str = "stable",
        architecture: str = "x64",
    ) -> UpdateCheckResult:
        """Check if a newer version is available on the server.

        Args:
            channel: Release channel (stable, beta, preview, internal).
            architecture: Device architecture (x64, arm64, both).

        Returns:
            UpdateCheckResult with update information.

        Raises:
            NetworkUnavailableError: Cannot reach server.
        """
        if not self._product_code:
            raise ValidationError("No product_code configured — set it in LicenseClient constructor")
        if not self._app_version:
            raise ValidationError("No app_version configured — set it in LicenseClient constructor")

        params = {
            "product_code": self._product_code,
            "current_version": self._app_version,
            "channel": channel,
            "architecture": architecture,
        }
        if platform.system() == "Windows":
            params["windows_version"] = platform.version()

        data = self._get("update/check", params=params)
        return UpdateCheckResult.model_validate(data)

    def download_update(
        self,
        release_id: int,
        *,
        dest_path: str | None = None,
        verify_sha256: bool = True,
    ) -> str:
        """Download an update installer to the local filesystem.

        Args:
            release_id: ID of the release to download.
            dest_path: Destination file path. If None, uses temp dir.
            verify_sha256: If True, verifies SHA256 checksum after download.

        Returns:
            Path to the downloaded file.

        Raises:
            NetworkUnavailableError: Cannot reach server.
            LicenseError: Download failed or SHA256 mismatch.
        """
        import hashlib
        import tempfile
        from pathlib import Path as PathLib

        url = f"{self._server_url}/api/update/download/{release_id}"
        params = {
            "device_fingerprint": self._fingerprint,
            "app_version": self._app_version,
        }
        if platform.system() == "Windows":
            params["windows_version"] = platform.version()

        if dest_path is None:
            dest_path = str(PathLib(tempfile.gettempdir()) / f"avs_update_{release_id}.exe")

        try:
            with httpx.stream(
                "GET",
                url,
                params=params,
                timeout=self._timeout * 10,
                follow_redirects=True,
            ) as resp:
                resp.raise_for_status()
                sha256 = hashlib.sha256()
                with open(dest_path, "wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        f.write(chunk)
                        sha256.update(chunk)
        except httpx.HTTPError as exc:
            raise NetworkUnavailableError(f"Download failed: {exc}", error_code="DOWNLOAD_FAILED")

        if verify_sha256:
            result = self.check_for_updates()
            if result.sha256 and result.sha256.lower() != sha256.hexdigest().lower():
                PathLib(dest_path).unlink(missing_ok=True)
                raise LicenseError(
                    "SHA256 checksum mismatch — file may be corrupted or tampered with",
                    error_code="SHA256_MISMATCH",
                )

        logger.info("Update downloaded to %s", dest_path)
        return dest_path

    def install_update(self, file_path: str, *, silent: bool = False) -> None:
        """Launch the installer to install an update.

        Args:
            file_path: Path to the downloaded installer.
            silent: If True, attempt silent installation (installer-dependent).

        Raises:
            LicenseError: If the installer cannot be launched.
        """
        import subprocess
        from pathlib import Path as PathLib

        p = PathLib(file_path)
        if not p.exists():
            raise LicenseError(f"Installer file not found: {file_path}", error_code="FILE_NOT_FOUND")

        args = [str(p)]
        if silent:
            args.append("/S")

        try:
            subprocess.Popen(args)
            logger.info("Installer launched: %s", file_path)
        except Exception as exc:
            raise LicenseError(f"Failed to launch installer: {exc}", error_code="INSTALL_FAILED")

    # ── Desktop Sync API (new architecture) ────────────────────

    def _authed_get(self, endpoint: str, token: str) -> dict:
        """Make an authenticated GET request to /api/customer/* endpoints."""
        url = f"{self._server_url}/api/customer/{endpoint}"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            response = self._http_client.get(url, headers=headers)
        except httpx.ConnectError as exc:
            raise NetworkUnavailableError(f"Cannot connect to server: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise NetworkUnavailableError(f"Request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkUnavailableError(f"HTTP error: {exc}") from exc
        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = {"detail": response.text}
            _raise_for_status(response.status_code, body)
        return response.json()

    def _authed_post(self, endpoint: str, token: str, payload: dict | None = None) -> dict:
        """Make an authenticated POST request to /api/customer/* endpoints."""
        url = f"{self._server_url}/api/customer/{endpoint}"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            response = self._http_client.post(url, json=payload or {}, headers=headers)
        except httpx.ConnectError as exc:
            raise NetworkUnavailableError(f"Cannot connect to server: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise NetworkUnavailableError(f"Request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkUnavailableError(f"HTTP error: {exc}") from exc
        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = {"detail": response.text}
            _raise_for_status(response.status_code, body)
        return response.json()

    def _authed_delete(self, endpoint: str, token: str) -> dict:
        """Make an authenticated DELETE request to /api/customer/* endpoints."""
        url = f"{self._server_url}/api/customer/{endpoint}"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            response = self._http_client.delete(url, headers=headers)
        except httpx.ConnectError as exc:
            raise NetworkUnavailableError(f"Cannot connect to server: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise NetworkUnavailableError(f"Request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkUnavailableError(f"HTTP error: {exc}") from exc
        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = {"detail": response.text}
            _raise_for_status(response.status_code, body)
        return response.json()

    def login(self, email: str, password: str) -> dict:
        """Authenticate with the server and receive JWT tokens.

        Args:
            email: Customer email address.
            password: Customer password.

        Returns:
            Dict with access_token, refresh_token, and customer info.

        Raises:
            NetworkUnavailableError: Cannot reach server.
            LicenseError: Invalid credentials.
        """
        url = f"{self._server_url}/api/customer/auth/login"
        payload = {"identifier": email, "password": password}
        try:
            response = self._http_client.post(url, json=payload)
        except httpx.ConnectError as exc:
            raise NetworkUnavailableError(f"Cannot connect to server: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise NetworkUnavailableError(f"Request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkUnavailableError(f"HTTP error: {exc}") from exc
        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = {"detail": response.text}
            _raise_for_status(response.status_code, body)
        return response.json()

    def sync(self, token: str) -> SyncResponse:
        """Full sync with the server — customer, subscription, license, features, devices.

        The desktop should call this on startup, after login, and periodically
        (e.g. every 30 minutes) to stay in sync.

        Args:
            token: JWT access token from login().

        Returns:
            SyncResponse with all customer data.

        Raises:
            NetworkUnavailableError: Cannot reach server.
            LicenseError: Invalid or expired token.
        """
        data = self._authed_get("sync", token)
        return SyncResponse.model_validate(data)

    def register_device(
        self,
        token: str,
        *,
        device_name: str | None = None,
        app_version: str | None = None,
    ) -> dict:
        """Register this device against the customer's active license.

        Uses the client's fingerprint. Server-side device limit is enforced.

        Args:
            token: JWT access token.
            device_name: Human-readable device name (defaults to platform node).
            app_version: App version (defaults to client's app_version).

        Returns:
            Dict with device info and license_key.

        Raises:
            NetworkUnavailableError: Cannot reach server.
            LicenseError: No active license or device limit reached.
            DeviceLimitExceededError: Device limit reached (HTTP 409).
        """
        payload = {
            "device_fingerprint": self._fingerprint,
            "device_name": device_name or platform.node(),
            "app_version": app_version or self._app_version,
            "windows_version": platform.version() if platform.system() == "Windows" else None,
        }
        return self._authed_post("device/register", token, payload)

    def heartbeat(
        self,
        token: str,
        *,
        app_version: str | None = None,
    ) -> dict:
        """Send a device heartbeat to update last_seen and metadata.

        Should be called periodically (e.g. every 5 minutes).

        Args:
            token: JWT access token.
            app_version: Current app version.

        Returns:
            Dict with device_id, status, last_seen, license_status.

        Raises:
            NetworkUnavailableError: Cannot reach server.
            LicenseError: Device not found.
        """
        payload = {
            "device_fingerprint": self._fingerprint,
            "app_version": app_version or self._app_version,
            "windows_version": platform.version() if platform.system() == "Windows" else None,
        }
        return self._authed_post("device/heartbeat", token, payload)

    def remove_device(self, token: str, device_id: str) -> dict:
        """Remove (deactivate) a registered device.

        Args:
            token: JWT access token.
            device_id: UUID of the device to remove.

        Returns:
            Dict with device_id and status.

        Raises:
            NetworkUnavailableError: Cannot reach server.
            LicenseError: Device not found.
        """
        return self._authed_delete(f"device/{device_id}", token)

    def list_devices(self, token: str) -> dict:
        """List all devices registered to the customer's license.

        Args:
            token: JWT access token.

        Returns:
            Dict with devices list, max_devices, and active_count.
        """
        return self._authed_get("devices", token)

    def get_features(self, token: str) -> dict:
        """Get feature flags for the customer's current plan.

        Args:
            token: JWT access token.

        Returns:
            Dict with plan and features list.
        """
        return self._authed_get("features", token)

    def refresh_license(self, token: str) -> dict:
        """Refresh the customer's active license.

        Updates last_refreshed_at and re-signs the license.

        Args:
            token: JWT access token.

        Returns:
            Dict with license info and refreshed flag.
        """
        return self._authed_post("license/refresh", token)

    def current_version(self) -> str | None:
        """Return the current application version."""
        return self._app_version

    def latest_version(self) -> str | None:
        """Check for updates and return the latest available version.

        Returns None if no update is available or product is not found.
        """
        try:
            result = self.check_for_updates()
            if result.update_available:
                return result.latest_version
            return result.latest_version
        except Exception:
            return None
