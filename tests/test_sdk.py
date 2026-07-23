"""Integration tests for the AVS License SDK."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.main import app
from app.models.device import Device
from app.models.license import License
from app.models.license_plan import LicensePlan
from app.models.user import User

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from avs_license_sdk import LicenseClient
from avs_license_sdk.exceptions import (
    ActivationFailedError,
    DeviceLimitExceededError,
    InvalidLicenseError,
    LicenseExpiredError,
    LicenseSuspendedError,
    NetworkUnavailableError,
    ValidationError,
    WrongDeviceError,
)
from avs_license_sdk.fingerprint import generate_fingerprint_for_testing
from avs_license_sdk.models import LicenseStatus

FP = "test-fp-001"
FP2 = "test-fp-002"


def _seed(session, **kw) -> tuple[User, LicensePlan, License]:
    user = User(email=kw.get("email", "sdk@example.com"), first_name="SDK", last_name="Test")
    session.add(user); session.flush()
    plan = LicensePlan(name=kw.get("plan", "Monthly"), duration_days=kw.get("days", 30),
                       max_devices=kw.get("max_devs", 2), is_active=kw.get("plan_active", True))
    session.add(plan); session.flush()
    now = datetime.now(timezone.utc)
    lic = License(license_key=kw.get("key", "AVS-SDK-0001"), user_id=user.id, plan_id=plan.id,
                  status=kw.get("status", "inactive"),
                  activation_date=kw.get("act_date"), expiry_date=kw.get("exp"),
                  grace_expiry=kw.get("grace"))
    session.add(lic); session.commit()
    return user, plan, lic


@pytest.fixture()
def sdk_client(db_session, tmp_path):
    def _override():
        yield db_session
    app.dependency_overrides[get_db] = _override
    from starlette.testclient import TestClient as StarletteTestClient
    http = StarletteTestClient(app)
    client = LicenseClient(server_url="http://testserver", fingerprint=FP,
                           storage_dir=tmp_path, grace_days=7, log_level=0)
    client._http_client = http
    yield client
    client._http_client = None
    app.dependency_overrides.clear()


class TestActivation:
    def test_first_activation(self, db_session, sdk_client):
        _seed(db_session)
        info = sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        assert info.activation_success
        assert info.status == "active"

    def test_repeated_activation_idempotent(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        info2 = sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        assert info2.activation_success

    def test_invalid_key(self, db_session, sdk_client):
        _seed(db_session)
        with pytest.raises(InvalidLicenseError):
            sdk_client.activate("NOPE", "sdk@example.com")

    def test_email_mismatch(self, db_session, sdk_client):
        _seed(db_session)
        with pytest.raises(ActivationFailedError):
            sdk_client.activate("AVS-SDK-0001", "wrong@example.com")

    def test_device_limit(self, db_session, sdk_client, tmp_path):
        _seed(db_session, max_devs=1)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        fp2 = generate_fingerprint_for_testing({"cpu": "other"})
        http = sdk_client._http_client
        c2 = LicenseClient(server_url="http://testserver", fingerprint=fp2,
                           storage_dir=tmp_path / "other", grace_days=7, log_level=0)
        c2._http_client = http
        with pytest.raises(DeviceLimitExceededError):
            c2.activate("AVS-SDK-0001", "sdk@example.com")
        c2._http_client = None

    def test_expired_license(self, db_session, sdk_client):
        now = datetime.now(timezone.utc)
        _seed(db_session, status="expired", exp=now - timedelta(days=5))
        with pytest.raises(LicenseExpiredError):
            sdk_client.activate("AVS-SDK-0001", "sdk@example.com")

    def test_revoked_license(self, db_session, sdk_client):
        _seed(db_session, status="revoked")
        with pytest.raises(LicenseSuspendedError):
            sdk_client.activate("AVS-SDK-0001", "sdk@example.com")


class TestValidation:
    def test_validate_success(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        result = sdk_client.validate()
        assert result.status == LicenseStatus.ACTIVE

    def test_validate_no_license(self, sdk_client):
        with pytest.raises(ValidationError):
            sdk_client.validate()

    def test_validate_wrong_device(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        # Change the device fingerprint in DB so it no longer matches
        dev = db_session.query(Device).filter_by(device_fingerprint=FP).first()
        dev.device_fingerprint = "changed-fp"
        db_session.commit()
        with pytest.raises(WrongDeviceError):
            sdk_client.validate()


class TestRefresh:
    def test_refresh_success(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        info = sdk_client.refresh()
        assert info.edition == "Monthly"

    def test_refresh_no_license(self, sdk_client):
        with pytest.raises(ValidationError):
            sdk_client.refresh()


class TestDeactivate:
    def test_deactivate_success(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        assert sdk_client.deactivate() is True
        assert not sdk_client._storage.exists()

    def test_deactivate_no_license(self, sdk_client):
        with pytest.raises(ValidationError):
            sdk_client.deactivate()


class TestStatus:
    def test_status_active(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        s = sdk_client.get_status()
        assert s.status == LicenseStatus.ACTIVE

    def test_status_no_license(self, sdk_client):
        s = sdk_client.get_status()
        assert s.status == LicenseStatus.INVALID

    def test_is_licensed_true(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        assert sdk_client.is_licensed() is True

    def test_is_licensed_false(self, sdk_client):
        assert sdk_client.is_licensed() is False

    def test_days_remaining(self, db_session, sdk_client):
        _seed(db_session, days=30)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        days = sdk_client.days_remaining()
        assert days is not None
        assert 0 <= days <= 30

    def test_remaining_devices(self, db_session, sdk_client):
        _seed(db_session, max_devs=3)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        assert sdk_client.remaining_devices() >= 1


class TestOffline:
    def test_offline_status_no_license(self, sdk_client):
        assert "No license" in sdk_client.offline_status()

    def test_offline_grace(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        assert "grace" in sdk_client.offline_status().lower()

    def test_offline_grace_expired(self, db_session, sdk_client, tmp_path):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        info = sdk_client._storage.load()
        info.last_validated = datetime.now(timezone.utc) - timedelta(days=30)
        sdk_client._storage.save(info)
        assert "expired" in sdk_client.offline_status().lower()


class TestStartup:
    def test_startup_no_license(self, sdk_client):
        s = sdk_client.startup()
        assert s.status == LicenseStatus.INVALID

    def test_startup_with_license(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        sdk_client.stop_auto_refresh()
        s = sdk_client.startup()
        assert s.status in (LicenseStatus.ACTIVE, LicenseStatus.OFFLINE_GRACE)
        sdk_client.stop_auto_refresh()


class TestStorage:
    def test_storage_persistence(self, db_session, sdk_client, tmp_path):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        assert sdk_client._storage.exists()
        loaded = sdk_client._storage.load()
        assert loaded is not None
        assert loaded.license_key == "AVS-SDK-0001"

    def test_storage_delete(self, db_session, sdk_client):
        _seed(db_session)
        sdk_client.activate("AVS-SDK-0001", "sdk@example.com")
        sdk_client._storage.delete()
        assert not sdk_client._storage.exists()
